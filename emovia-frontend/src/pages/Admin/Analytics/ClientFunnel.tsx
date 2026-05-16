// src/pages/Admin/Analytics/ClientFunnel.tsx
// Client onboarding funnel: registered → email verified → onboarding complete → first session.

import React, { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import Toast from '../../../components/common/Toast/Toast';
import styles from './Analytics.module.css';

interface FunnelStage {
  stage: string;
  count: number;
  conversion_rate?: number;
}

const ClientFunnel: React.FC = () => {
  const navigate = useNavigate();
  const [funnel, setFunnel] = useState<FunnelStage[]>([]);
  const [loading, setLoading] = useState(true);
  const [toast, setToast] = useState<{ message: string; type: 'success' | 'error' | 'info' } | null>(null);

  useEffect(() => {
    const fetchData = async () => {
      setLoading(true);
      try {
        const response = await fetch('/api/analytics/client-funnel/', {
          headers: { Authorization: `Bearer ${localStorage.getItem('access_token')}` },
        });
        if (!response.ok) throw new Error('Failed to fetch client funnel');
        const data = await response.json();
        setFunnel(data.stages || []);
      } catch (err) {
        console.error('Client funnel error:', err);
        setToast({ message: 'Failed to load client funnel', type: 'error' });
      } finally {
        setLoading(false);
      }
    };
    fetchData();
  }, []);

  if (loading) return <div className={styles.loadingSpinner} />;
  if (funnel.length === 0) return <div className={styles.errorState}>No funnel data available</div>;

  const maxCount = Math.max(...funnel.map(s => s.count));

  return (
    <div className={styles.container}>
      {toast && <Toast message={toast.message} type={toast.type} onClose={() => setToast(null)} />}
      
      <div className={styles.header}>
        <button onClick={() => navigate('/admin/analytics')} className={styles.backBtn}>← Back to Analytics</button>
        <h1>Client Onboarding Funnel</h1>
      </div>

      <div className={styles.funnelContainer}>
        {funnel.map((stage, idx) => (
          <div key={stage.stage} className={styles.funnelStage}>
            <div className={styles.funnelBarWrapper}>
              <div className={styles.funnelBar} style={{ width: `${(stage.count / maxCount) * 100}%` }}>
                <span className={styles.funnelCount}>{stage.count}</span>
              </div>
            </div>
            <div className={styles.funnelInfo}>
              <span className={styles.funnelStageName}>{stage.stage.replace(/_/g, ' ').toUpperCase()}</span>
              {stage.conversion_rate !== undefined && (
                <span className={styles.funnelRate}>↓ {stage.conversion_rate}%</span>
              )}
            </div>
          </div>
        ))}
      </div>

      <div className={styles.insightBox}>
        <h3>Insights</h3>
        {funnel[0] && funnel[funnel.length - 1] && (
          <p>Overall conversion to first session: {((funnel[funnel.length - 1].count / funnel[0].count) * 100).toFixed(1)}%</p>
        )}
      </div>
    </div>
  );
};

export default ClientFunnel;