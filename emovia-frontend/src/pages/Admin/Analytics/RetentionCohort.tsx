// src/pages/Admin/Analytics/RetentionCohort.tsx
// User retention cohort analysis: percentage of users returning after signup.

import React, { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import Toast from '../../../components/common/Toast/Toast';
import styles from './Analytics.module.css';

interface CohortRow {
  cohort_month: string;
  total_users: number;
  week1: number;
  week2: number;
  week3: number;
  week4: number;
  week8: number;
  week12: number;
}

const RetentionCohort: React.FC = () => {
  const navigate = useNavigate();
  const [cohorts, setCohorts] = useState<CohortRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [userType, setUserType] = useState<'all' | 'clients' | 'peers'>('all');
  const [toast, setToast] = useState<{ message: string; type: 'success' | 'error' | 'info' } | null>(null);

  useEffect(() => {
    const fetchData = async () => {
      setLoading(true);
      try {
        const response = await fetch(`/api/analytics/retention/?type=${userType}`, {
          headers: { Authorization: `Bearer ${localStorage.getItem('access_token')}` },
        });
        if (!response.ok) throw new Error('Failed to fetch retention data');
        const data = await response.json();
        setCohorts(data.cohorts || []);
      } catch (err) {
        console.error('Retention error:', err);
        setToast({ message: 'Failed to load retention data', type: 'error' });
      } finally {
        setLoading(false);
      }
    };
    fetchData();
  }, [userType]);

  if (loading) return <div className={styles.loadingSpinner} />;
  if (cohorts.length === 0) return <div className={styles.errorState}>No retention data available</div>;

  const getRetentionClass = (rate: number): string => {
    if (rate >= 50) return styles.highRetention;
    if (rate >= 30) return styles.mediumRetention;
    return styles.lowRetention;
  };

  return (
    <div className={styles.container}>
      {toast && <Toast message={toast.message} type={toast.type} onClose={() => setToast(null)} />}
      
      <div className={styles.header}>
        <button onClick={() => navigate('/admin/analytics')} className={styles.backBtn}>← Back to Analytics</button>
        <h1>User Retention Cohort</h1>
        <div className={styles.userTypeTabs}>
          <button className={`${styles.userTypeTab} ${userType === 'all' ? styles.active : ''}`} onClick={() => setUserType('all')}>All Users</button>
          <button className={`${styles.userTypeTab} ${userType === 'clients' ? styles.active : ''}`} onClick={() => setUserType('clients')}>Clients</button>
          <button className={`${styles.userTypeTab} ${userType === 'peers' ? styles.active : ''}`} onClick={() => setUserType('peers')}>Peers</button>
        </div>
      </div>

      <div className={styles.cohortTable}>
        <div className={styles.tableHeader}>
          <span>Cohort</span>
          <span>Users</span>
          <span>Week 1</span>
          <span>Week 2</span>
          <span>Week 3</span>
          <span>Week 4</span>
          <span>Week 8</span>
          <span>Week 12</span>
        </div>
        {cohorts.map(cohort => (
          <div key={cohort.cohort_month} className={styles.cohortRow}>
            <span className={styles.cohortMonth}>{cohort.cohort_month}</span>
            <span>{cohort.total_users}</span>
            <span className={getRetentionClass(cohort.week1)}>{cohort.week1}%</span>
            <span className={getRetentionClass(cohort.week2)}>{cohort.week2}%</span>
            <span className={getRetentionClass(cohort.week3)}>{cohort.week3}%</span>
            <span className={getRetentionClass(cohort.week4)}>{cohort.week4}%</span>
            <span className={getRetentionClass(cohort.week8)}>{cohort.week8}%</span>
            <span className={getRetentionClass(cohort.week12)}>{cohort.week12}%</span>
          </div>
        ))}
      </div>
    </div>
  );
};

export default RetentionCohort;