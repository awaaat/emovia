// src/api/organizations.ts
// REST API client for multi-tenant organization management.
// All endpoints require authentication and appropriate organization role permissions.

import { apiClient } from './client';
import { PaginatedResponse } from '../types';

// ============================================================================
// Types (aligned with organizations serializers)
// ============================================================================

export type OrganizationTier = 'free' | 'pro' | 'enterprise';
export type OrganizationRole = 'owner' | 'admin' | 'peer' | 'client' | 'billing';
export type InvitationStatus = 'pending' | 'accepted' | 'expired' | 'cancelled';
export type BillingPeriod = 'monthly' | 'yearly';
export type SubscriptionStatus = 'active' | 'canceled' | 'past_due' | 'trialing' | 'incomplete';
export type PaymentStatus = 'pending' | 'paid' | 'failed' | 'refunded';
export type AuditAction = string; // e.g., 'member_added', 'role_changed', 'subscription_updated'

// Organization (list view)
export interface OrganizationListItem {
  id: string;
  slug: string;
  name: string;
  tier: OrganizationTier;
  is_active: boolean;
  is_suspended: boolean;
  member_count: number;
  created_at: string;
}

// Organization (detail view)
export interface OrganizationDetail extends Omit<OrganizationListItem, 'member_count'> {
  legal_name?: string;
  email?: string;
  phone?: string;
  website?: string;
  address_line1?: string;
  address_line2?: string;
  city?: string;
  state?: string;
  postal_code?: string;
  country?: string;
  logo_url?: string;
  favicon_url?: string;
  primary_color?: string;
  secondary_color?: string;
  email_logo_url?: string;
  subscription_start?: string;
  subscription_end?: string;
  max_users?: number;
  max_peers?: number;
  max_clients?: number;
  storage_limit_mb?: number;
  features?: any;
  data_residency?: string;
  requires_consent?: boolean;
  consent_version?: number;
  members: OrganizationMembership[];
  feature_flags: OrganizationFeatureFlag[];
  subscription_info: Subscription | null;
  created_at: string;
  updated_at: string;
}

// Create organization
export interface OrganizationCreate {
  slug: string;
  name: string;
  legal_name?: string;
  email?: string;
  phone?: string;
  website?: string;
  address_line1?: string;
  address_line2?: string;
  city?: string;
  state?: string;
  postal_code?: string;
  country?: string;
  logo_url?: string;
  primary_color?: string;
  secondary_color?: string;
}

// Update organization (partial)
export type OrganizationUpdate = Partial<Pick<OrganizationDetail,
  'name' | 'legal_name' | 'email' | 'phone' | 'website' |
  'address_line1' | 'address_line2' | 'city' | 'state' | 'postal_code' | 'country' |
  'logo_url' | 'favicon_url' | 'primary_color' | 'secondary_color' | 'email_logo_url' |
  'data_residency' | 'requires_consent' | 'consent_version'
>>;

// Organization Membership
export interface OrganizationMembership {
  id: string;
  organization_id: string;
  user_id: string;
  user_email: string;
  user_first_name: string;
  user_last_name: string;
  role: OrganizationRole;
  is_active: boolean;
  invited_by_email?: string;
  invited_at?: string;
  joined_at?: string;
  left_at?: string;
  created_at: string;
  updated_at: string;
}

export interface AddMemberPayload {
  user_id: string;
  role: OrganizationRole;
}

export interface ChangeMemberRolePayload {
  role: OrganizationRole;
}

// Invitations
export interface OrganizationInvitation {
  id: string;
  organization_id: string;
  email: string;
  role: OrganizationRole;
  invited_by_email: string;
  token: string;
  expires_at: string;
  is_expired: boolean;
  status: InvitationStatus;
  created_at: string;
}

export interface CreateInvitationPayload {
  email: string;
  role?: OrganizationRole;  // defaults to 'client'
}

export interface AcceptInvitationPayload {
  token: string;
}

// Billing
export interface BillingPlan {
  id: string;
  name: string;
  tier: OrganizationTier;
  price_monthly?: number;
  price_yearly?: number;
  max_users?: number;
  max_peers?: number;
  max_clients?: number;
  storage_limit_mb?: number;
  features: string[];
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface Subscription {
  current_period_end?: string;
  id: string;
  organization_id: string;
  plan_id: string;
  plan_name: string;
  plan_tier: OrganizationTier;
  billing_period: BillingPeriod;
  status: SubscriptionStatus;
  start_date: string;
  end_date?: string;
  cancel_at_period_end: boolean;
  cancelled_at?: string;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface CreateSubscriptionPayload {
  plan_id: string;
  billing_period: BillingPeriod;
  start_date?: string;
}

export interface CancelSubscriptionPayload {
  cancel_immediately?: boolean;
}

// Feature Flags
export interface OrganizationFeatureFlag {
  id: string;
  feature_key: string;
  is_enabled: boolean;
  config?: any;
  updated_at: string;
}

export interface UpdateFeatureFlagsPayload {
  flags: Record<string, boolean>;  // key -> enabled
}

// Domains
export interface OrganizationDomain {
  id: string;
  domain: string;
  is_verified: boolean;
  verified_at?: string;
  created_at: string;
}

export interface AddDomainPayload {
  domain: string;
}

export interface VerifyDomainPayload {
  token: string;
}

// Audit Logs
export interface OrganizationAuditLog {
  id: string;
  organization_id: string;
  actor_email: string;
  action: AuditAction;
  details?: any;
  ip_address?: string;
  user_agent?: string;
  created_at: string;
}

// Dashboard summary
export interface OrganizationDashboardSummary {
  total_members: number;
  total_peers: number;
  total_clients: number;
  active_sessions_30d: number;
  storage_used_mb: number;
  storage_limit_mb: number;
  subscription_status: string;
  pending_invitations: number;
  recently_active: Array<{
    user_email: string;
    last_active_at: string;
  }>;
}

// ============================================================================
// Helper: build URL with query parameters
// ============================================================================
function buildUrl(base: string, params?: Record<string, any>): string {
  if (!params) return base;
  const searchParams = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== '') {
      searchParams.append(key, String(value));
    }
  });
  const queryString = searchParams.toString();
  return queryString ? `${base}?${queryString}` : base;
}

// ============================================================================
// API Client
// ============================================================================

export const organizationsApi = {
  // -------------------------------------------------------------------------
  // Organization CRUD
  // -------------------------------------------------------------------------
  getMyOrganizations: (params?: { page?: number; page_size?: number }): Promise<PaginatedResponse<OrganizationListItem>> =>
    apiClient.get(buildUrl('/api/organizations/', params)),

  createOrganization: (data: OrganizationCreate): Promise<OrganizationDetail> =>
    apiClient.post('/api/organizations/', data),

  getOrganization: (slug: string): Promise<OrganizationDetail> =>
    apiClient.get(`/api/organizations/${slug}/`),

  updateOrganization: (slug: string, data: OrganizationUpdate): Promise<OrganizationDetail> =>
    apiClient.patch(`/api/organizations/${slug}/`, data),

  // -------------------------------------------------------------------------
  // Memberships
  // -------------------------------------------------------------------------
  getMembers: (slug: string, params?: { role?: OrganizationRole; page?: number; page_size?: number }): Promise<PaginatedResponse<OrganizationMembership>> =>
    apiClient.get(buildUrl(`/api/organizations/${slug}/members/`, params)),

  addMember: (slug: string, data: AddMemberPayload): Promise<OrganizationMembership> =>
    apiClient.post(`/api/organizations/${slug}/members/`, data),

  removeMember: (slug: string, userId: string): Promise<void> =>
    apiClient.delete(`/api/organizations/${slug}/members/${userId}/`),

  changeMemberRole: (slug: string, userId: string, data: ChangeMemberRolePayload): Promise<OrganizationMembership> =>
    apiClient.patch(`/api/organizations/${slug}/members/${userId}/`, data),

  // -------------------------------------------------------------------------
  // Invitations
  // -------------------------------------------------------------------------
  getInvitations: (slug: string, params?: { page?: number; page_size?: number }): Promise<PaginatedResponse<OrganizationInvitation>> =>
    apiClient.get(buildUrl(`/api/organizations/${slug}/invitations/`, params)),

  createInvitation: (slug: string, data: CreateInvitationPayload): Promise<OrganizationInvitation> =>
    apiClient.post(`/api/organizations/${slug}/invitations/`, data),

  cancelInvitation: (slug: string, invitationId: string): Promise<void> =>
    apiClient.delete(`/api/organizations/${slug}/invitations/${invitationId}/`),

  // Public endpoint to accept invitation (requires authentication)
  acceptInvitation: (data: AcceptInvitationPayload): Promise<{ detail: string; organization_id: string }> =>
    apiClient.post('/api/organizations/invitations/accept/', data),

  // -------------------------------------------------------------------------
  // Subscription
  // -------------------------------------------------------------------------
  getSubscription: (slug: string): Promise<Subscription> =>
    apiClient.get(`/api/organizations/${slug}/subscription/`),

  createOrUpdateSubscription: (slug: string, data: CreateSubscriptionPayload): Promise<Subscription> =>
    apiClient.post(`/api/organizations/${slug}/subscription/`, data),

  cancelSubscription: (slug: string, cancelImmediately?: boolean): Promise<Subscription> =>
    apiClient.post(`/api/organizations/${slug}/subscription/cancel/`, { cancel_immediately: cancelImmediately ?? false }),

  // -------------------------------------------------------------------------
  // Feature Flags
  // -------------------------------------------------------------------------
  getFeatureFlags: (slug: string): Promise<OrganizationFeatureFlag[]> =>
    apiClient.get(`/api/organizations/${slug}/features/`),

  updateFeatureFlags: (slug: string, data: UpdateFeatureFlagsPayload): Promise<{ detail: string }> =>
    apiClient.patch(`/api/organizations/${slug}/features/`, data),

  // -------------------------------------------------------------------------
  // Domains
  // -------------------------------------------------------------------------
  getDomains: (slug: string): Promise<OrganizationDomain[]> =>
    apiClient.get(`/api/organizations/${slug}/domains/`),

  addDomain: (slug: string, data: AddDomainPayload): Promise<OrganizationDomain> =>
    apiClient.post(`/api/organizations/${slug}/domains/`, data),

  verifyDomain: (slug: string, domainId: string, data: VerifyDomainPayload): Promise<OrganizationDomain> =>
    apiClient.post(`/api/organizations/${slug}/domains/${domainId}/verify/`, data),

  // -------------------------------------------------------------------------
  // Audit Logs
  // -------------------------------------------------------------------------
  getAuditLogs: (slug: string, params?: { page?: number; page_size?: number }): Promise<PaginatedResponse<OrganizationAuditLog>> =>
    apiClient.get(buildUrl(`/api/organizations/${slug}/audit-logs/`, params)),

  // -------------------------------------------------------------------------
  // Dashboard Summary
  // -------------------------------------------------------------------------
  getDashboardSummary: (slug: string): Promise<OrganizationDashboardSummary> =>
    apiClient.get(`/api/organizations/${slug}/dashboard/`),
};