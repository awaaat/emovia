// src/pages/Admin/BadgeManagement/BadgeManagement.tsx
// Admin badge management: view all badges (including hidden), edit, create new, manually award to users.

import React, { useState, useEffect, useCallback } from 'react';
import { gamificationApi, BadgeDefinition } from '../../../api/gamification';
import Toast from '../../../components/common/Toast/Toast';
import styles from './BadgeManagement.module.css';

type BadgeCategory = string;
type BadgeRarity = 'common' | 'rare' | 'epic' | 'legendary';
type BadgeRole = 'any' | 'client' | 'peer';

const BadgeManagement: React.FC = () => {
  const [badges, setBadges] = useState<BadgeDefinition[]>([]);
  const [loading, setLoading] = useState(true);
  const [showForm, setShowForm] = useState(false);
  const [editingBadge, setEditingBadge] = useState<BadgeDefinition | null>(null);
  const [awardingBadgeKey, setAwardingBadgeKey] = useState<string | null>(null);
  const [awardUserId, setAwardUserId] = useState('');
  const [toast, setToast] = useState<{ message: string; type: 'success' | 'error' | 'info' } | null>(null);
  const [formData, setFormData] = useState({
    badge_key: '',
    name: '',
    description: '',
    category: '',
    rarity: 'common' as BadgeRarity,
    icon_url: '',
    icon_emoji: '🏅',
    color_hex: '#ffd700',
    xp_reward: 50,
    is_active: true,
    is_hidden: false,
    role: 'any' as BadgeRole,
    sort_order: 0,
  });

  const loadBadges = useCallback(async () => {
    setLoading(true);
    try {
      const data = await gamificationApi.admin.getAllBadges();
      setBadges(data.badges);
    } catch (err) {
      console.error('Failed to load badges:', err);
      setToast({ message: 'Failed to load badges', type: 'error' });
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadBadges();
  }, [loadBadges]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    try {
      const url = editingBadge
        ? `/api/gamification/admin/badges/${editingBadge.badge_key}/`
        : '/api/gamification/admin/badges/';
      const method = editingBadge ? 'PUT' : 'POST';
      const response = await fetch(url, {
        method,
        headers: {
          'Authorization': `Bearer ${localStorage.getItem('access_token')}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify(formData),
      });
      if (!response.ok) throw new Error('Failed to save badge');
      setToast({ message: editingBadge ? 'Badge updated' : 'Badge created', type: 'success' });
      setShowForm(false);
      setEditingBadge(null);
      setFormData({
        badge_key: '',
        name: '',
        description: '',
        category: '',
        rarity: 'common',
        icon_url: '',
        icon_emoji: '🏅',
        color_hex: '#ffd700',
        xp_reward: 50,
        is_active: true,
        is_hidden: false,
        role: 'any',
        sort_order: 0,
      });
      loadBadges();
    } catch (err) {
      setToast({ message: 'Failed to save badge', type: 'error' });
    } finally {
      setLoading(false);
    }
  };

  const handleAwardBadge = async (badgeKey: string) => {
    if (!awardUserId.trim()) {
      setToast({ message: 'Please enter a user ID or email', type: 'error' });
      return;
    }
    setAwardingBadgeKey(badgeKey);
    try {
      // For simplicity, assume user_id is passed; backend may need UUID.
      await gamificationApi.admin.awardBadge(badgeKey, awardUserId);
      setToast({ message: `Badge awarded to user ${awardUserId}`, type: 'success' });
      setAwardUserId('');
      setAwardingBadgeKey(null);
    } catch (err) {
      setToast({ message: 'Failed to award badge', type: 'error' });
    } finally {
      setAwardingBadgeKey(null);
    }
  };

  const handleDeleteBadge = async (badgeKey: string) => {
    if (!window.confirm(`Delete badge "${badgeKey}"? This action cannot be undone.`)) return;
    try {
      await fetch(`/api/gamification/admin/badges/${badgeKey}/`, {
        method: 'DELETE',
        headers: { Authorization: `Bearer ${localStorage.getItem('access_token')}` },
      });
      setToast({ message: 'Badge deleted', type: 'success' });
      loadBadges();
    } catch (err) {
      setToast({ message: 'Failed to delete badge', type: 'error' });
    }
  };

  const handleEdit = (badge: BadgeDefinition) => {
    setEditingBadge(badge);
    setFormData({
      badge_key: badge.badge_key,
      name: badge.name,
      description: badge.description,
      category: badge.category,
      rarity: badge.rarity as BadgeRarity,
      icon_url: badge.icon_url || '',
      icon_emoji: badge.icon_emoji || '🏅',
      color_hex: badge.color_hex || '#ffd700',
      xp_reward: badge.xp_reward,
      is_active: true, // BadgeDefinition may not have is_active? We'll assume
      is_hidden: false,
      role: 'any',
      sort_order: 0,
    });
    setShowForm(true);
  };

  if (loading && badges.length === 0) return <div className={styles.loadingSpinner} />;

  return (
    <div className={styles.container}>
      {toast && <Toast message={toast.message} type={toast.type} onClose={() => setToast(null)} />}
      
      <div className={styles.header}>
        <h1>Badge Management</h1>
        <button onClick={() => { setShowForm(true); setEditingBadge(null); }} className={styles.createBtn}>+ Create New Badge</button>
      </div>

      {showForm && (
        <div className={styles.formCard}>
          <h2>{editingBadge ? 'Edit Badge' : 'New Badge'}</h2>
          <form onSubmit={handleSubmit}>
            <div className={styles.formRow}>
              <div className={styles.formGroup}>
                <label>Badge Key (unique identifier) *</label>
                <input type="text" value={formData.badge_key} onChange={e => setFormData({...formData, badge_key: e.target.value})} required disabled={!!editingBadge} />
              </div>
              <div className={styles.formGroup}>
                <label>Name *</label>
                <input type="text" value={formData.name} onChange={e => setFormData({...formData, name: e.target.value})} required />
              </div>
            </div>
            <div className={styles.formGroup}>
              <label>Description</label>
              <textarea value={formData.description} onChange={e => setFormData({...formData, description: e.target.value})} rows={2} />
            </div>
            <div className={styles.formRow}>
              <div className={styles.formGroup}>
                <label>Category</label>
                <input type="text" value={formData.category} onChange={e => setFormData({...formData, category: e.target.value})} />
              </div>
              <div className={styles.formGroup}>
                <label>Rarity</label>
                <select value={formData.rarity} onChange={e => setFormData({...formData, rarity: e.target.value as BadgeRarity})}>
                  <option value="common">Common</option>
                  <option value="rare">Rare</option>
                  <option value="epic">Epic</option>
                  <option value="legendary">Legendary</option>
                </select>
              </div>
              <div className={styles.formGroup}>
                <label>Role</label>
                <select value={formData.role} onChange={e => setFormData({...formData, role: e.target.value as BadgeRole})}>
                  <option value="any">Any</option>
                  <option value="client">Client Only</option>
                  <option value="peer">Peer Only</option>
                </select>
              </div>
            </div>
            <div className={styles.formRow}>
              <div className={styles.formGroup}>
                <label>Icon URL</label>
                <input type="url" value={formData.icon_url} onChange={e => setFormData({...formData, icon_url: e.target.value})} />
              </div>
              <div className={styles.formGroup}>
                <label>Icon Emoji</label>
                <input type="text" value={formData.icon_emoji} onChange={e => setFormData({...formData, icon_emoji: e.target.value})} />
              </div>
              <div className={styles.formGroup}>
                <label>Color Hex</label>
                <input type="color" value={formData.color_hex} onChange={e => setFormData({...formData, color_hex: e.target.value})} />
              </div>
            </div>
            <div className={styles.formRow}>
              <div className={styles.formGroup}>
                <label>XP Reward</label>
                <input type="number" value={formData.xp_reward} onChange={e => setFormData({...formData, xp_reward: parseInt(e.target.value)})} />
              </div>
              <div className={styles.formGroup}>
                <label>Sort Order</label>
                <input type="number" value={formData.sort_order} onChange={e => setFormData({...formData, sort_order: parseInt(e.target.value)})} />
              </div>
            </div>
            <div className={styles.formRow}>
              <label className={styles.checkboxLabel}>
                <input type="checkbox" checked={formData.is_active} onChange={e => setFormData({...formData, is_active: e.target.checked})} />
                Active
              </label>
              <label className={styles.checkboxLabel}>
                <input type="checkbox" checked={formData.is_hidden} onChange={e => setFormData({...formData, is_hidden: e.target.checked})} />
                Hidden (not shown until earned)
              </label>
            </div>
            <div className={styles.formActions}>
              <button type="button" onClick={() => { setShowForm(false); setEditingBadge(null); }} className={styles.cancelBtn}>Cancel</button>
              <button type="submit" className={styles.saveBtn}>{editingBadge ? 'Update' : 'Create'}</button>
            </div>
          </form>
        </div>
      )}

      <div className={styles.badgesList}>
        <h2>All Badges</h2>
        <div className={styles.badgesTable}>
          <div className={styles.tableHeader}>
            <span>Key</span>
            <span>Name</span>
            <span>Category</span>
            <span>Rarity</span>
            <span>XP</span>
            <span>Actions</span>
          </div>
          {badges.map(badge => (
            <div key={badge.badge_key} className={styles.badgeRow}>
              <span className={styles.badgeKey}>{badge.badge_key}</span>
              <span><span className={styles.badgeEmoji}>{badge.icon_emoji || '🏅'}</span> {badge.name}</span>
              <span>{badge.category}</span>
              <span className={`${styles.rarity} ${styles[badge.rarity]}`}>{badge.rarity}</span>
              <span>{badge.xp_reward}</span>
              <span className={styles.actionsCell}>
                <button onClick={() => handleEdit(badge)} className={styles.editBtn}>Edit</button>
                <button onClick={() => { setAwardingBadgeKey(badge.badge_key); }} className={styles.awardBtn}>Award</button>
                <button onClick={() => handleDeleteBadge(badge.badge_key)} className={styles.deleteBtn}>Delete</button>
              </span>
              {awardingBadgeKey === badge.badge_key && (
                <div className={styles.awardFormInline}>
                  <input type="text" placeholder="User ID or Email" value={awardUserId} onChange={e => setAwardUserId(e.target.value)} />
                  <button onClick={() => handleAwardBadge(badge.badge_key)} className={styles.confirmAwardBtn}>Confirm</button>
                  <button onClick={() => setAwardingBadgeKey(null)} className={styles.cancelAwardBtn}>Cancel</button>
                </div>
              )}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};

export default BadgeManagement;