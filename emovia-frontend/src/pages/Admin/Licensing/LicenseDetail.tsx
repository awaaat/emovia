// src/pages/Admin/Licensing/LicenseDetail.tsx
// Detailed view of a single license, with usage statistics and ability to revoke.

import React, { useState, useEffect } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import Toast from '../../../components/common/Toast/Toast';
import styles from './Licensing.module.css';

interface License {
  id: string;
  key: string;
  organization_id: string;
  organization_name: string;
  tier: string;
  seats: number;
  used_seats: number;
  expires_at: string;
  status: 'active' | 'expired' | 'revoked';
  issued_by: string;
  issued_at: string;
  revoked_at?: string;
  revoked_by?: string;
}

interface UsageData {
  users: Array<{ email: string; role: string; last_active: string }>;
}

const LicenseDetail: React.FC = () => {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const [license, setLicense] = useState<License | null>(null);
  const [usage, setUsage] = useState<UsageData | null>(null);
  const [loading, setLoading] = useState(true);
  const [toast, setToast] = useState<{ message: string; type: 'success' | 'error' | 'info' } | null>(null);

  useEffect(() => {
    const fetchData = async () => {
      if (!id) return;
      setLoading(true);
      try {
        const [licenseRes, usageRes] = await Promise.all([
          fetch(`/api/admin/licenses/${id}/`, {
            headers: { Authorization: `Bearer ${localStorage.getItem('access_token')}` },
          }),
          fetch(`/api/admin/licenses/${id}/usage/`, {
            headers: { Authorization: `Bearer ${localStorage.getItem('access_token')}` },
          }),
        ]);
        if (!licenseRes.ok) throw new Error('License not found');
        const licenseData = await licenseRes.json();
        setLicense(licenseData);
        if (usageRes.ok) {
          const usageData = await usageRes.json();
          setUsage(usageData);
        }
      } catch (err) {
        console.error('Error loading license details:', err);
        setToast({ message: 'Failed to load license details', type: 'error' });
      } finally {
        setLoading(false);
      }
    };
    fetchData();
  }, [id]);

  const handleRevoke = async () => {
    if (!window.confirm('Revoke this license? This action cannot be undone.')) return;
    try {
      const response = await fetch(`/api/admin/licenses/${id}/revoke/`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${localStorage.getItem('access_token')}` },
      });
      if (!response.ok) throw new Error('Failed to revoke license');
      setToast({ message: 'License revoked', type: 'success' });
      // Refresh license data
      const updated = await fetch(`/api/admin/licenses/${id}/`, {
        headers: { Authorization: `Bearer ${localStorage.getItem('access_token')}` },
      });
      if (updated.ok) {
        const data = await updated.json();
        setLicense(data);
      }
    } catch (err) {
      setToast({ message: 'Failed to revoke license', type: 'error' });
    }
  };

  if (loading) return <div className={styles.loadingSpinner} />;
  if (!license) return <div className={styles.errorState}>License not found</div>;

  return (
    <div className={styles.container}>
      {toast && <Toast message={toast.message} type={toast.type} onClose={() => setToast(null)} />}
      
      <div className={styles.header}>
        <button onClick={() => navigate('/admin/licenses')} className={styles.backBtn}>← Back to Licenses</button>
        <h1>License Details</h1>
      </div>

      <div className={styles.detailCard}>
        <div className={styles.detailRow}>
          <span className={styles.label}>License Key:</span>
          <span className={styles.licenseKey}>{license.key}</span>
        </div>
        <div className={styles.detailRow}>
          <span className={styles.label}>Organization:</span>
          <span>{license.organization_name}</span>
        </div>
        <div className={styles.detailRow}>
          <span className={styles.label}>Tier:</span>
          <span className={styles.tierBadge}>{license.tier}</span>
        </div>
        <div className={styles.detailRow}>
          <span className={styles.label}>Seats:</span>
          <span>{license.used_seats} / {license.seats} used</span>
        </div>
        <div className={styles.detailRow}>
          <span className={styles.label}>Status:</span>
          <span className={`${styles.statusBadge} ${styles[license.status]}`}>{license.status}</span>
        </div>
        <div className={styles.detailRow}>
          <span className={styles.label}>Issued:</span>
          <span>{new Date(license.issued_at).toLocaleString()} by {license.issued_by}</span>
        </div>
        <div className={styles.detailRow}>
          <span className={styles.label}>Expires:</span>
          <span>{new Date(license.expires_at).toLocaleString()}</span>
        </div>
        {license.revoked_at && (
          <div className={styles.detailRow}>
            <span className={styles.label}>Revoked:</span>
            <span>{new Date(license.revoked_at).toLocaleString()} by {license.revoked_by}</span>
          </div>
        )}
        {license.status === 'active' && (
          <div className={styles.revokeSection}>
            <button onClick={handleRevoke} className={styles.revokeBtn}>Revoke License</button>
          </div>
        )}
      </div>

      {usage && usage.users && usage.users.length > 0 && (
        <div className={styles.usageCard}>
          <h2>Users on this license</h2>
          <div className={styles.usersTable}>
            <div className={styles.tableHeader}>
              <span>Email</span>
              <span>Role</span>
              <span>Last Active</span>
            </div>
            {usage.users.map(user => (
              <div key={user.email} className={styles.userRow}>
                <span>{user.email}</span>
                <span>{user.role}</span>
                <span>{user.last_active ? new Date(user.last_active).toLocaleDateString() : 'Never'}</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
};

export default LicenseDetail;