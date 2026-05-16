// src/pages/Admin/AI/TaskMonitor/TaskMonitor.tsx
// AI Task Monitor: view AI processing tasks (journal reflections, risk assessments, etc.)

import React, { useState, useEffect, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import Toast from '../../../../components/common/Toast/Toast';
import styles from './TaskMonitor.module.css';

interface AIProcessingTask {
  id: string;
  task_type: string;        // e.g., 'journal_reflection', 'risk_assessment', 'triage'
  status: 'pending' | 'processing' | 'completed' | 'failed';
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
  attempts: number;
  error: string | null;
  user_id?: string;
  metadata: Record<string, any>;
}

const TaskMonitor: React.FC = () => {
  const navigate = useNavigate();
  const [tasks, setTasks] = useState<AIProcessingTask[]>([]);
  const [loading, setLoading] = useState(true);
  const [filterStatus, setFilterStatus] = useState<string>('all');
  const [toast, setToast] = useState<{ message: string; type: 'success' | 'error' | 'info' } | null>(null);

  const loadTasks = useCallback(async () => {
    setLoading(true);
    try {
      const url = filterStatus !== 'all' 
        ? `/api/ai/tasks/?status=${filterStatus}`
        : '/api/ai/tasks/';
      const response = await fetch(url, {
        headers: { Authorization: `Bearer ${localStorage.getItem('access_token')}` },
      });
      if (!response.ok) throw new Error('Failed to load AI tasks');
      const data = await response.json();
      setTasks(data.results || data.tasks || []);
    } catch (err) {
      console.error('Failed to load tasks:', err);
      setToast({ message: 'Failed to load AI tasks', type: 'error' });
    } finally {
      setLoading(false);
    }
  }, [filterStatus]);

  useEffect(() => {
    loadTasks();
    // Poll every 10 seconds for updates
    const interval = setInterval(loadTasks, 10000);
    return () => clearInterval(interval);
  }, [loadTasks]);

  const handleRetry = async (taskId: string) => {
    try {
      const response = await fetch(`/api/ai/tasks/${taskId}/retry/`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${localStorage.getItem('access_token')}` },
      });
      if (!response.ok) throw new Error('Retry failed');
      setToast({ message: 'Task queued for retry', type: 'success' });
      loadTasks();
    } catch (err) {
      setToast({ message: 'Failed to retry task', type: 'error' });
    }
  };

  const getStatusBadgeClass = (status: string) => {
    switch (status) {
      case 'pending': return styles.statusPending;
      case 'processing': return styles.statusProcessing;
      case 'completed': return styles.statusCompleted;
      case 'failed': return styles.statusFailed;
      default: return '';
    }
  };

  if (loading && tasks.length === 0) return <div className={styles.loadingSpinner} />;

  return (
    <div className={styles.container}>
      {toast && <Toast message={toast.message} type={toast.type} onClose={() => setToast(null)} />}
      
      <div className={styles.header}>
        <button onClick={() => navigate('/admin/dashboard')} className={styles.backBtn}>← Back to Dashboard</button>
        <h1>AI Task Monitor</h1>
        <div className={styles.filterBar}>
          <button className={`${styles.filterBtn} ${filterStatus === 'all' ? styles.active : ''}`} onClick={() => setFilterStatus('all')}>All</button>
          <button className={`${styles.filterBtn} ${filterStatus === 'pending' ? styles.active : ''}`} onClick={() => setFilterStatus('pending')}>Pending</button>
          <button className={`${styles.filterBtn} ${filterStatus === 'processing' ? styles.active : ''}`} onClick={() => setFilterStatus('processing')}>Processing</button>
          <button className={`${styles.filterBtn} ${filterStatus === 'completed' ? styles.active : ''}`} onClick={() => setFilterStatus('completed')}>Completed</button>
          <button className={`${styles.filterBtn} ${filterStatus === 'failed' ? styles.active : ''}`} onClick={() => setFilterStatus('failed')}>Failed</button>
        </div>
      </div>

      <div className={styles.tasksTable}>
        <div className={styles.tableHeader}>
          <span>ID</span>
          <span>Type</span>
          <span>User</span>
          <span>Status</span>
          <span>Created</span>
          <span>Attempts</span>
          <span>Actions</span>
        </div>
        {tasks.length === 0 ? (
          <div className={styles.emptyState}>No AI tasks found</div>
        ) : (
          tasks.map(task => (
            <div key={task.id} className={styles.taskRow}>
              <span className={styles.taskId}>{task.id.slice(0, 8)}</span>
              <span>{task.task_type.replace(/_/g, ' ')}</span>
              <span>{task.user_id ? task.user_id.slice(0, 8) : '—'}</span>
              <span className={`${styles.taskStatus} ${getStatusBadgeClass(task.status)}`}>{task.status}</span>
              <span>{new Date(task.created_at).toLocaleString()}</span>
              <span>{task.attempts}</span>
              <span>
                {task.status === 'failed' && (
                  <button onClick={() => handleRetry(task.id)} className={styles.retryBtn}>Retry</button>
                )}
                {task.status === 'processing' && <span className={styles.spinnerSmall} />}
              </span>
            </div>
          ))
        )}
      </div>
    </div>
  );
};

export default TaskMonitor;