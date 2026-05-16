// src/pages/Admin/Licensing/LicenseList.tsx
// License management: list all licenses, issue new licenses, revoke.

import React, { useState, useEffect, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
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
}

const LicenseList: React.FC = () => {
  const navigate = useNavigate();
  const [licenses, setLicenses] = useState<License[]>([]);
  const [loading, setLoading] = useState(true);
  const [showForm, setShowForm] = useState(false);
  const [formData, setFormData] = useState({
    organization_id: '',
    tier: 'free',
    seats: 10,
    expires_days: 365,
  });
  const [toast, setToast] = useState<{ message: string; type: 'success' | 'error' | 'info' } | null>(null);
  const [organizations, setOrganizations] = useState<{ id: string; name: string }[]>([]);

  const loadLicenses = useCallback(async () => {
    setLoading(true);
    try {
      const response = await fetch('/api/admin/licenses/', {
        headers: { Authorization: `Bearer ${localStorage.getItem('access_token')}` },
      });
      if (!response.ok) throw new Error('Failed to fetch licenses');
      const data = await response.json();
      setLicenses(data.results || data.licenses || []);
    } catch (err) {
      console.error('Error loading licenses:', err);
      setToast({ message: 'Failed to load licenses', type: 'error' });
    } finally {
      setLoading(false);
    }
  }, []);

  const loadOrganizations = useCallback(async () => {
    try {
      const response = await fetch('/api/organizations/?page_size=100', {
        headers: { Authorization: `Bearer ${localStorage.getItem('access_token')}` },
      });
      if (response.ok) {
        const data = await response.json();
        setOrganizations(data.results || []);
      }
    } catch (err) {
      console.error('Error loading organizations:', err);
    }
  }, []);

  useEffect(() => {
    loadLicenses();
    loadOrganizations();
  }, [loadLicenses, loadOrganizations]);

  const handleIssueLicense = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      const response = await fetch('/api/admin/licenses/', {
        method: 'POST',
        headers: {
          'Authorization': `Bearer ${localStorage.getItem('access_token')}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify(formData),
      });
      if (!response.ok) throw new Error('Failed to issue license');
      setToast({ message: 'License issued successfully', type: 'success' });
      setShowForm(false);
      setFormData({ organization_id: '', tier: 'free', seats: 10, expires_days: 365 });
      loadLicenses();
    } catch (err) {
      setToast({ message: 'Failed to issue license', type: 'error' });
    }
  };

  const handleRevokeLicense = async (licenseId: string) => {
    if (!window.confirm('Revoke this license? This action cannot be undone.')) return;
    try {
      const response = await fetch(`/api/admin/licenses/${licenseId}/revoke/`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${localStorage.getItem('access_token')}` },
      });
      if (!response.ok) throw new Error('Failed to revoke license');
      setToast({ message: 'License revoked', type: 'success' });
      loadLicenses();
    } catch (err) {
      setToast({ message: 'Failed to revoke license', type: 'error' });
    }
  };

  if (loading) return <div className={styles.loadingSpinner} />;

  return (
    <div className={styles.container}>
      {toast && <Toast message={toast.message} type={toast.type} onClose={() => setToast(null)} />}
      
      <div className={styles.header}>
        <button onClick={() => navigate('/admin/dashboard')} className={styles.backBtn}>← Back to Dashboard</button>
        <h1>License Management</h1>
        <button onClick={() => setShowForm(true)} className={styles.createBtn}>+ Issue New License</button>
      </div>

      {showForm && (
        <div className={styles.formCard}>
          <h2>Issue New License</h2>
          <form onSubmit={handleIssueLicense}>
            <div className={styles.formGroup}>
              <label>Organization</label>
              <select
                value={formData.organization_id}
                onChange={e => setFormData({ ...formData, organization_id: e.target.value })}
                required
              >
                <option value="">Select Organization</option>
                {organizations.map(org => (
                  <option key={org.id} value={org.id}>{org.name}</option>
                ))}
              </select>
            </div>
            <div className={styles.formRow}>
              <div className={styles.formGroup}>
                <label>Tier</label>
                <select value={formData.tier} onChange={e => setFormData({ ...formData, tier: e.target.value })}>
                  <option value="free">Free</option>
                  <option value="pro">Pro</option>
                  <option value="enterprise">Enterprise</option>
                </select>
              </div>
              <div className={styles.formGroup}>
                <label>Seats</label>
                <input type="number" min="1" value={formData.seats} onChange={e => setFormData({ ...formData, seats: parseInt(e.target.value) })} />
              </div>
              <div className={styles.formGroup}>
                <label>Expires (days)</label>
                <input type="number" min="1" value={formData.expires_days} onChange={e => setFormData({ ...formData, expires_days: parseInt(e.target.value) })} />
              </div>
            </div>
            <div className={styles.formActions}>
              <button type="button" onClick={() => setShowForm(false)} className={styles.cancelBtn}>Cancel</button>
              <button type="submit" className={styles.saveBtn}>Issue License</button>
            </div>
          </form>
        </div>
      )}

      <div className={styles.licensesTable}>
        <div className={styles.tableHeader}>
          <span>License Key</span>
          <span>Organization</span>
          <span>Tier</span>
          <span>Seats</span>
          <span>Status</span>
          <span>Expires</span>
          <span>Actions</span>
        </div>
        {licenses.length === 0 ? (
          <div className={styles.emptyState}>No licenses found</div>
        ) : (
          licenses.map(license => (
            <div key={license.id} className={styles.licenseRow}>
              <span className={styles.licenseKey}>{license.key}</span>
              <span>{license.organization_name}</span>
              <span className={styles.tierBadge}>{license.tier}</span>
              <span>{license.used_seats}/{license.seats}</span>
              <span className={`${styles.statusBadge} ${styles[license.status]}`}>{license.status}</span>
              <span>{new Date(license.expires_at).toLocaleDateString()}</span>
              <span>
                <button onClick={() => navigate(`/admin/licenses/${license.id}`)} className={styles.viewBtn}>View</button>
                {license.status === 'active' && (
                  <button onClick={() => handleRevokeLicense(license.id)} className={styles.revokeBtn}>Revoke</button>
                )}
              </span>
            </div>
          ))
        )}
      </div>
    </div>
  );
};

export default LicenseList;