// src/api/resources.ts
// REST API client for resources: categories, resources, collections, crisis hotlines, user progress.
// Handles both user-facing endpoints and admin CRUD.

import { apiClient } from './client';
import { PaginatedResponse } from '../types';

// ============================================================================
// Types (aligned with resources serializers)
// ============================================================================

export type ResourceType = 'article' | 'video' | 'audio' | 'external_link' | 'exercise';
export type Audience = 'client' | 'peer' | 'both';
export type Difficulty = 'beginner' | 'intermediate' | 'advanced';
export type ProgressStatus = 'not_started' | 'in_progress' | 'completed' | 'bookmarked';

// Resource Category
export interface ResourceCategory {
  id: string;
  name: string;
  slug: string;
  description?: string;
  parent?: string | null;
  parent_name?: string | null;
  sort_order: number;
  is_active: boolean;
  icon?: string;
  child_count: number;
  created_at: string;
  updated_at: string;
}

export interface ResourceCategoryCreate {
  name: string;
  slug?: string;
  description?: string;
  parent?: string | null;
  sort_order?: number;
  icon?: string;
}

// Resource (list view – slim)
export interface ResourceListItem {
  id: string;
  slug: string;
  title: string;
  summary?: string;
  resource_type: ResourceType;
  resource_type_display: string;
  cover_image_url?: string;
  estimated_minutes?: number;
  audience: Audience;
  audience_display: string;
  is_crisis_resource: boolean;
  featured: boolean;
  published_at?: string;
  view_count: number;
  helpful_count: number;
  helpful_percentage: number;
  category_names: string[];
}

// Resource (detail view – full)
export interface ResourceDetail extends Omit<ResourceListItem, 'summary' | 'category_names'> {
  summary?: string;
  content?: string;
  topics?: string[];
  categories: ResourceCategory[];
  difficulty?: Difficulty;
  difficulty_display?: string;
  video_url?: string;
  audio_url?: string;
  external_url?: string;
  pdf_file?: string;
  emergency_phone?: string;
  emergency_instructions?: string;
  is_available: boolean;
  user_progress?: {
    status: ProgressStatus;
    progress_percent: number;
    started_at?: string;
    completed_at?: string;
    bookmarked_at?: string;
  } | null;
  user_feedback?: {
    helpful: boolean;
    comment: string;
  } | null;
  created_at: string;
  updated_at: string;
}

// User resource progress
export interface UserResourceProgress {
  id: string;
  resource_id: string;
  resource_title: string;
  resource_slug: string;
  resource_cover?: string;
  status: ProgressStatus;
  progress_percent: number;
  started_at?: string;
  completed_at?: string;
  bookmarked_at?: string;
  created_at: string;
  updated_at: string;
}

export interface ProgressUpdatePayload {
  status?: ProgressStatus;
  progress_percent?: number;
  exercise_data?: any;
}

export interface BookmarkTogglePayload {
  bookmarked: boolean;
}

// Resource feedback
export interface ResourceFeedback {
  id: string;
  resource_id: string;
  resource_title: string;
  helpful: boolean;
  comment?: string;
  user_name?: string;
  created_at: string;
}

export interface FeedbackCreatePayload {
  helpful: boolean;
  comment?: string;
}

// Resource Collection
export interface CollectionResource {
  id: string;
  resource_id: string;
  resource_title: string;
  resource_slug: string;
  sort_order: number;
}

export interface ResourceCollection {
  id: string;
  name: string;
  slug: string;
  description?: string;
  cover_image_url?: string;
  audience: Audience;
  audience_display: string;
  is_published: boolean;
  sort_order: number;
  resources: CollectionResource[];
  resource_count: number;
  created_at: string;
  updated_at: string;
}

export interface ResourceCollectionCreate {
  name: string;
  slug?: string;
  description?: string;
  cover_image_url?: string;
  audience?: Audience;
  sort_order?: number;
}

export interface AddToCollectionPayload {
  resource_id: string;
  sort_order?: number;
}

// Crisis Hotline
export interface CrisisHotline {
  id: string;
  country_code: string;
  region?: string;
  name: string;
  phone_number: string;
  sms_number?: string;
  is_24h: boolean;
  website?: string;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

// Dashboard summary (admin)
export interface ResourceDashboardSummary {
  total_resources: number;
  published_resources: number;
  crisis_resources: number;
  total_views: number;
  total_completions: number;
  avg_helpful_percentage: number;
  top_resources: ResourceListItem[];
}

// Crisis endpoint response
export interface CrisisResourcesResponse {
  resources: ResourceListItem[];
  hotlines: CrisisHotline[];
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

export const resourcesApi = {
  // -------------------------------------------------------------------------
  // Categories (user – read only; admin adds via admin methods)
  // -------------------------------------------------------------------------
  getCategories: (params?: { page?: number; page_size?: number }): Promise<PaginatedResponse<ResourceCategory>> =>
    apiClient.get(buildUrl('/api/resources/categories/', params)),

  getCategory: (slug: string): Promise<ResourceCategory> =>
    apiClient.get(`/api/resources/categories/${slug}/`),

  // -------------------------------------------------------------------------
  // Resources (user)
  // -------------------------------------------------------------------------
  getResources: (params?: {
    q?: string;
    type?: ResourceType;
    topic?: string;
    category?: string;
    crisis?: boolean;
    page?: number;
    page_size?: number;
  }): Promise<PaginatedResponse<ResourceListItem>> =>
    apiClient.get(buildUrl('/api/resources/', params)),

  getResource: (slug: string): Promise<ResourceDetail> =>
    apiClient.get(`/api/resources/${slug}/`),

  getCrisisResources: (params?: { country?: string }): Promise<CrisisResourcesResponse> =>
    apiClient.get(buildUrl('/api/resources/crisis/', params)),

  // User actions on a resource
  logResourceView: (slug: string): Promise<{ detail: string }> =>
    apiClient.post(`/api/resources/${slug}/view/`, {}),

  updateProgress: (slug: string, data: ProgressUpdatePayload): Promise<UserResourceProgress> =>
    apiClient.post(`/api/resources/${slug}/progress/`, data),

  toggleBookmark: (slug: string, data: BookmarkTogglePayload): Promise<{ bookmarked: boolean }> =>
    apiClient.post(`/api/resources/${slug}/bookmark/`, data),

  submitFeedback: (slug: string, data: FeedbackCreatePayload): Promise<{ detail: string }> =>
    apiClient.post(`/api/resources/${slug}/feedback/`, data),

  // My resources (user-specific lists)
  getMyInProgressResources: (): Promise<UserResourceProgress[]> =>
    apiClient.get('/api/resources/my/progress/'),

  getMyBookmarkedResources: (): Promise<UserResourceProgress[]> =>
    apiClient.get('/api/resources/my/bookmarks/'),

  // -------------------------------------------------------------------------
  // Admin-only endpoints (categories, resources, collections, hotlines)
  // These will 403 for non-admin users.
  // -------------------------------------------------------------------------
  admin: {
    // Categories
    createCategory: (data: ResourceCategoryCreate): Promise<ResourceCategory> =>
      apiClient.post('/api/resources/admin/categories/', data),

    updateCategory: (id: string, data: Partial<ResourceCategoryCreate>): Promise<ResourceCategory> =>
      apiClient.patch(`/api/resources/admin/categories/${id}/`, data),

    deleteCategory: (id: string): Promise<void> =>
      apiClient.delete(`/api/resources/admin/categories/${id}/`),

    // Resources
    createResource: (data: Partial<ResourceDetail>): Promise<ResourceDetail> =>
      apiClient.post('/api/resources/admin/resources/', data),

    updateResource: (id: string, data: Partial<ResourceDetail>): Promise<ResourceDetail> =>
      apiClient.patch(`/api/resources/admin/resources/${id}/`, data),

    deleteResource: (id: string, hard?: boolean): Promise<void> =>
      apiClient.delete(buildUrl(`/api/resources/admin/resources/${id}/`, { hard })),

    publishResource: (id: string): Promise<{ detail: string }> =>
      apiClient.post(`/api/resources/admin/resources/${id}/publish/`, {}),

    unpublishResource: (id: string): Promise<{ detail: string }> =>
      apiClient.post(`/api/resources/admin/resources/${id}/unpublish/`, {}),

    // Collections
    getCollections: (params?: { page?: number; page_size?: number }): Promise<PaginatedResponse<ResourceCollection>> =>
      apiClient.get(buildUrl('/api/resources/admin/collections/', params)),

    createCollection: (data: ResourceCollectionCreate): Promise<ResourceCollection> =>
      apiClient.post('/api/resources/admin/collections/', data),

    addResourceToCollection: (collectionSlug: string, data: AddToCollectionPayload): Promise<{ detail: string }> =>
      apiClient.post(`/api/resources/admin/collections/${collectionSlug}/add/`, data),

    removeResourceFromCollection: (collectionSlug: string, resourceId: string): Promise<{ detail: string }> =>
      apiClient.post(`/api/resources/admin/collections/${collectionSlug}/remove/`, { resource_id: resourceId }),

    // Crisis Hotlines
    getHotlines: (params?: { page?: number; page_size?: number; country_code?: string }): Promise<PaginatedResponse<CrisisHotline>> =>
      apiClient.get(buildUrl('/api/resources/admin/hotlines/', params)),

    createHotline: (data: Omit<CrisisHotline, 'id' | 'created_at' | 'updated_at'>): Promise<CrisisHotline> =>
      apiClient.post('/api/resources/admin/hotlines/', data),

    updateHotline: (id: string, data: Partial<CrisisHotline>): Promise<CrisisHotline> =>
      apiClient.patch(`/api/resources/admin/hotlines/${id}/`, data),

    deleteHotline: (id: string): Promise<void> =>
      apiClient.delete(`/api/resources/admin/hotlines/${id}/`),

    // Dashboard summary
    getDashboardSummary: (): Promise<ResourceDashboardSummary> =>
      apiClient.get('/api/resources/admin/dashboard/'),
  },
};