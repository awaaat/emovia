// src/pages/Admin/Analytics/TopicTrends.tsx
// Topic trends analytics: most discussed topics in sessions, popularity over time.

import React, { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import Toast from '../../../components/common/Toast/Toast';
import styles from './Analytics.module.css';

interface TopicData {
  topic: string;
  count: number;
  trend: number;
}

interface TopicTrend {
  topic: string;
  sessions: Array<{ date: string; count: number }>;
}

const TopicTrends: React.FC = () => {
  const navigate = useNavigate();
  const [topTopics, setTopTopics] = useState<TopicData[]>([]);
  const [trends, setTrends] = useState<TopicTrend[]>([]);
  const [loading, setLoading] = useState(true);
  const [range, setRange] = useState<'week' | 'month' | 'quarter'>('month');
  const [selectedTopic, setSelectedTopic] = useState<string>('');
  const [toast, setToast] = useState<{ message: string; type: 'success' | 'error' | 'info' } | null>(null);

  useEffect(() => {
    const fetchData = async () => {
      setLoading(true);
      try {
        const response = await fetch(`/api/analytics/topics/?range=${range}`, {
          headers: { Authorization: `Bearer ${localStorage.getItem('access_token')}` },
        });
        if (!response.ok) throw new Error('Failed to fetch topic trends');
        const data = await response.json();
        setTopTopics(data.top_topics || []);
        setTrends(data.trends || []);
        if (data.top_topics?.length && !selectedTopic) {
          setSelectedTopic(data.top_topics[0].topic);
        }
      } catch (err) {
        console.error('Topic trends error:', err);
        setToast({ message: 'Failed to load topic trends', type: 'error' });
      } finally {
        setLoading(false);
      }
    };
    fetchData();
  }, [range]);

  const selectedTopicData = trends.find(t => t.topic === selectedTopic);
  const maxCount = Math.max(...(selectedTopicData?.sessions.map(s => s.count) || [0]), 1);

  if (loading) return <div className={styles.loadingSpinner} />;

  return (
    <div className={styles.container}>
      {toast && <Toast message={toast.message} type={toast.type} onClose={() => setToast(null)} />}
      
      <div className={styles.header}>
        <button onClick={() => navigate('/admin/analytics')} className={styles.backBtn}>← Back to Analytics</button>
        <h1>Topic Trends</h1>
        <div className={styles.rangeTabs}>
          <button className={`${styles.rangeTab} ${range === 'week' ? styles.active : ''}`} onClick={() => setRange('week')}>Week</button>
          <button className={`${styles.rangeTab} ${range === 'month' ? styles.active : ''}`} onClick={() => setRange('month')}>Month</button>
          <button className={`${styles.rangeTab} ${range === 'quarter' ? styles.active : ''}`} onClick={() => setRange('quarter')}>Quarter</button>
        </div>
      </div>

      <div className={styles.twoColumnGrid}>
        <div className={styles.topTopicsList}>
          <h3>Most Discussed Topics</h3>
          {topTopics.length === 0 ? (
            <p>No topic data available</p>
          ) : (
            topTopics.map(topic => (
              <div
                key={topic.topic}
                className={`${styles.topicItem} ${selectedTopic === topic.topic ? styles.active : ''}`}
                onClick={() => setSelectedTopic(topic.topic)}
              >
                <span className={styles.topicName}>{topic.topic}</span>
                <div className={styles.topicStats}>
                  <span className={styles.topicCount}>{topic.count} sessions</span>
                  <span className={topic.trend >= 0 ? styles.trendUp : styles.trendDown}>
                    {topic.trend > 0 ? `+${topic.trend}%` : `${topic.trend}%`}
                  </span>
                </div>
              </div>
            ))
          )}
        </div>

        <div className={styles.topicChart}>
          <h3>{selectedTopic || 'Select a topic'} Trend</h3>
          {selectedTopicData ? (
            <div className={styles.barChart}>
              {selectedTopicData.sessions.map(day => (
                <div key={day.date} className={styles.barWrapper}>
                  <div className={styles.bar} style={{ height: `${(day.count / maxCount) * 100}%` }} />
                  <span className={styles.barLabel}>{new Date(day.date).getDate()}</span>
                </div>
              ))}
            </div>
          ) : (
            <p>Select a topic to view trend</p>
          )}
        </div>
      </div>
    </div>
  );
};

export default TopicTrends;