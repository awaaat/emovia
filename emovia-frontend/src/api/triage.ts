// src/api/triage.ts
// REST API client for triage module: assessments, safety plans, wellbeing, pathways, flags, etc.
// All endpoints require authentication. Staff-only endpoints are documented.

import { apiClient } from './client';
import { PaginatedResponse } from '../types';

// ============================================================================
// Types (aligned with triage serializers)
// ============================================================================

export type RiskLevel = 'none' | 'low' | 'medium' | 'high' | 'critical';
export type TriggerSource = 'chat_message' | 'journal_entry' | 'mood_log' | 'moderator' | 'scheduled';
export type ResolutionStatus = 'open' | 'routed' | 'resolved';
export type EscalationStatus = 'pending' | 'acknowledged' | 'resolved';
export type FollowUpStatus = 'pending' | 'in_progress' | 'completed' | 'overdue';
export type PathwayStepStatus = 'pending' | 'in_progress' | 'completed' | 'skipped';
export type FlagType = 'harassment' | 'self_harm' | 'suicide' | 'abuse' | 'spam' | 'other';

// TriageAssessment
export interface TriageAssessment {
  id: string;
  user: string;
  triggered_by: string | null;
  trigger_source: TriggerSource;
  text_snippet?: string;
  mood_score?: number | null;
  energy_level?: number | null;
  algorithmic_risk: RiskLevel;
  algorithmic_severity: number;
  confidence_score: number;
  risk_factors: string[];
  overridden_risk?: RiskLevel | null;
  overridden_severity?: number | null;
  override_reason?: string;
  overridden_by?: string | null;
  resolution_status: ResolutionStatus;
  resolution_note?: string;
  soft_deleted_at?: string | null;
  created_at: string;
  updated_at: string;
}

// SafetyPlan & version
export interface SafetyPlanVersion {
  id: string;
  plan: string;
  version_number: number;
  created_by: string;
  warning_signs: string;
  coping_strategies: string;
  people_places: string;
  professionals: string;
  environment_safety: string;
  reasons_to_live: string;
  approved: boolean;
  notes: string;
  created_at: string;
}

export interface SafetyPlan {
  id: string;
  user: string;
  active_version: SafetyPlanVersion | null;
  is_archived: boolean;
  created_at: string;
}

export interface EmergencyContact {
  id: string;
  user: string;
  name: string;
  phone: string;
  relationship: string;
  is_primary: boolean;
  notes: string;
  created_at: string;
  updated_at: string;
}

export interface CrisisEvent {
  id: string;
  user: string;
  assessment: string | null;
  event_type: 'crisis_detected' | 'self_harm_risk' | 'suicide_risk' | 'emergency_contacted' | 'safety_plan_activated' | 'user_panic' | 'moderator_escalated';
  risk_level_at_time: RiskLevel;
  description: string;
  action_taken: string;
  external_ref: string;
  occurred_at: string;
  created_at: string;
}

export interface IntakeAssessment {
  id: string;
  user: string;
  conducted_by: string;
  data: any;
  completed_at: string | null;
  created_at: string;
}

export interface RoutingDecision {
  id: string;
  assessment: string;
  recommended_action: string;
  recommended_owner: string | null;
  routing_reason: string;
  metadata: any;
  created_at: string;
}

export interface EscalationRule {
  id: string;
  name: string;
  condition: string;
  action: string;
  priority: number;
  is_active: boolean;
}

export interface SafetyCheck {
  id: string;
  user: string;
  room_id?: string;
  message_id?: string;
  text_checked: string;
  result: string;
  risk_level: RiskLevel;
  created_at: string;
}

export interface Intervention {
  id: string;
  name: string;
  description: string;
  category: string;
  content: string;
  is_active: boolean;
  intervention_type?: string;
}

export interface PathwayStep {
  id: string;
  pathway: string;
  order: number;
  intervention: string | null;
  status: PathwayStepStatus;
  due_at: string | null;
  completed_at: string | null;
  notes: string;
  created_at: string;
  updated_at: string;
}

export interface Pathway {
  id: string;
  user: string;
  name: string;
  description: string;
  is_active: boolean;
  started_at: string;
  completed_at: string | null;
  created_by: string;
  steps: PathwayStep[];
}

export interface WellbeingProfile {
  user: string;
  current_mood_score: number | null;
  mood_trend: 'improving' | 'stable' | 'declining' | null;
  average_sleep_hours: number | null;
  energy_level: number | null;
  stress_level: number | null;
  risk_level: RiskLevel;
  last_assessment_at: string | null;
  last_journal_entry_at: string | null;
  last_session_at: string | null;
  crisis_count_7d: number;
  crisis_count_30d: number;
  needs_reassessment: boolean;
  updated_at: string;
}

export interface ConversationFlag {
  id: string;
  user: string;
  raised_by: string;
  resolved_by: string | null;
  flag_type: FlagType;
  reason: string;
  message_id?: string;
  room_id?: string;
  is_resolved: boolean;
  resolved_at?: string | null;
  created_at: string;
  updated_at: string;
}

export interface ModerationEscalation {
  id: string;
  assessment: string | null;
  crisis_event: string | null;
  status: EscalationStatus;
  priority: string;
  assigned_to: string | null;
  moderator: string | null;
  notes: string;
  acknowledged_at?: string | null;
  resolved_at?: string | null;
  created_at: string;
}

export interface FollowUpTask {
  id: string;
  user: string;
  assessment: string | null;
  title: string;
  description: string;
  due_date: string;
  status: FollowUpStatus;
  assigned_to: string | null;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface MoodUpdateResponse {
  profile: WellbeingProfile;
  recommendations: Intervention[];
  risk_level: string;
  message: string;
}

// ============================================================================
// Helper to build query string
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

export const triageApi = {
  // -------------------------------------------------------------------------
  // Triage Assessments
  // -------------------------------------------------------------------------
  getAssessments: (params?: { page?: number; page_size?: number }): Promise<PaginatedResponse<TriageAssessment>> =>
    apiClient.get(buildUrl('/api/triage/assessments/', params)),

  getMyAssessments: (params?: { page?: number; page_size?: number }): Promise<PaginatedResponse<TriageAssessment>> =>
    apiClient.get(buildUrl('/api/triage/assessments/my_assessments/', params)),

  getAssessment: (id: string): Promise<TriageAssessment> =>
    apiClient.get(`/api/triage/assessments/${id}/`),

  createAssessment: (data: { user: string; text_snippet?: string; mood_score?: number; energy_level?: number; trigger_source?: TriggerSource }): Promise<TriageAssessment> =>
    apiClient.post('/api/triage/assessments/', data),

  overrideAssessment: (id: string, risk?: RiskLevel, severity?: number, reason?: string): Promise<TriageAssessment> =>
    apiClient.post(`/api/triage/assessments/${id}/override/`, { risk, severity, reason }),

  resolveAssessment: (id: string, resolutionStatus: 'resolved' | 'routed', note?: string): Promise<TriageAssessment> =>
    apiClient.post(`/api/triage/assessments/${id}/resolve/`, { status: resolutionStatus, note }),

  getAssessmentRouting: (id: string): Promise<RoutingDecision> =>
    apiClient.get(`/api/triage/assessments/${id}/routing/`),

  getAssessmentRecommendations: (id: string): Promise<Intervention[]> =>
    apiClient.get(`/api/triage/assessments/${id}/recommendations/`),

  // -------------------------------------------------------------------------
  // Intake Assessments
  // -------------------------------------------------------------------------
  getIntakes: (params?: { page?: number; page_size?: number }): Promise<PaginatedResponse<IntakeAssessment>> =>
    apiClient.get(buildUrl('/api/triage/intake/', params)),

  createIntake: (data: any): Promise<IntakeAssessment> =>
    apiClient.post('/api/triage/intake/', data),

  // -------------------------------------------------------------------------
  // Safety Checks
  // -------------------------------------------------------------------------
  getSafetyChecks: (params?: { page?: number; page_size?: number }): Promise<PaginatedResponse<SafetyCheck>> =>
    apiClient.get(buildUrl('/api/triage/safety-checks/', params)),

  createSafetyCheck: (data: { user: string; room_id?: string; message_id?: string; text_checked: string }): Promise<SafetyCheck> =>
    apiClient.post('/api/triage/safety-checks/', data),

  // -------------------------------------------------------------------------
  // Safety Plans
  // -------------------------------------------------------------------------
  getSafetyPlans: (params?: { page?: number; page_size?: number }): Promise<PaginatedResponse<SafetyPlan>> =>
    apiClient.get(buildUrl('/api/triage/safety-plans/', params)),

  getSafetyPlan: (id: string): Promise<SafetyPlan> =>
    apiClient.get(`/api/triage/safety-plans/${id}/`),

  createSafetyPlan: (data: { user: string; warning_signs?: string; coping_strategies?: string; people_places?: string; professionals?: string; environment_safety?: string; reasons_to_live?: string }): Promise<SafetyPlan> =>
    apiClient.post('/api/triage/safety-plans/', data),

  addSafetyPlanVersion: (planId: string, versionData: { warning_signs?: string; coping_strategies?: string; people_places?: string; professionals?: string; environment_safety?: string; reasons_to_live?: string }): Promise<SafetyPlan> =>
    apiClient.post(`/api/triage/safety-plans/${planId}/new_version/`, versionData),

  archiveSafetyPlan: (planId: string): Promise<{ status: string }> =>
    apiClient.post(`/api/triage/safety-plans/${planId}/archive/`),

  getSafetyPlanVersions: (planId: string): Promise<SafetyPlanVersion[]> =>
    apiClient.get(`/api/triage/safety-plans/${planId}/versions/`),

  // -------------------------------------------------------------------------
  // Escalations
  // -------------------------------------------------------------------------
  getEscalations: (params?: { page?: number; page_size?: number; status?: EscalationStatus }): Promise<PaginatedResponse<ModerationEscalation>> =>
    apiClient.get(buildUrl('/api/triage/escalations/', params)),

  acknowledgeEscalation: (id: string): Promise<ModerationEscalation> =>
    apiClient.post(`/api/triage/escalations/${id}/acknowledge/`),

  resolveEscalation: (id: string, notes?: string): Promise<ModerationEscalation> =>
    apiClient.post(`/api/triage/escalations/${id}/resolve/`, { notes }),

  // -------------------------------------------------------------------------
  // Follow-up Tasks
  // -------------------------------------------------------------------------
  getFollowUpTasks: (params?: { page?: number; page_size?: number; status?: FollowUpStatus }): Promise<PaginatedResponse<FollowUpTask>> =>
    apiClient.get(buildUrl('/api/triage/follow-up-tasks/', params)),

  completeFollowUpTask: (id: string, notes?: string): Promise<FollowUpTask> =>
    apiClient.post(`/api/triage/follow-up-tasks/${id}/complete/`, { notes }),

  // -------------------------------------------------------------------------
  // Routing Decisions
  // -------------------------------------------------------------------------
  getRoutingDecisions: (params?: { page?: number; page_size?: number; assessment?: string }): Promise<PaginatedResponse<RoutingDecision>> =>
    apiClient.get(buildUrl('/api/triage/routing-decisions/', params)),

  // -------------------------------------------------------------------------
  // Escalation Rules (admin only)
  // -------------------------------------------------------------------------
  getEscalationRules: (): Promise<EscalationRule[]> =>
    apiClient.get('/api/triage/escalation-rules/'),

  createEscalationRule: (data: Partial<EscalationRule>): Promise<EscalationRule> =>
    apiClient.post('/api/triage/escalation-rules/', data),

  updateEscalationRule: (id: string, data: Partial<EscalationRule>): Promise<EscalationRule> =>
    apiClient.patch(`/api/triage/escalation-rules/${id}/`, data),

  deleteEscalationRule: (id: string): Promise<void> =>
    apiClient.delete(`/api/triage/escalation-rules/${id}/`),

  // -------------------------------------------------------------------------
  // Pathways
  // -------------------------------------------------------------------------
  getPathways: (params?: { page?: number; page_size?: number; is_active?: boolean }): Promise<PaginatedResponse<Pathway>> =>
    apiClient.get(buildUrl('/api/triage/pathways/', params)),

  getPathway: (id: string): Promise<Pathway> =>
    apiClient.get(`/api/triage/pathways/${id}/`),

  createPathway: (data: { user: string; name: string; description?: string }): Promise<Pathway> =>
    apiClient.post('/api/triage/pathways/', data),

  addPathwayStep: (pathwayId: string, interventionId: string): Promise<Pathway> =>
    apiClient.post(`/api/triage/pathways/${pathwayId}/add_step/`, { intervention_id: interventionId }),

  completePathwayStep: (pathwayId: string, stepId: string): Promise<{ status: string }> =>
    apiClient.post(`/api/triage/pathways/${pathwayId}/step/${stepId}/complete/`),

  skipPathwayStep: (pathwayId: string, stepId: string): Promise<{ status: string }> =>
    apiClient.post(`/api/triage/pathways/${pathwayId}/skip_step/`, { step_id: stepId }),

  completePathway: (pathwayId: string): Promise<Pathway> =>
    apiClient.post(`/api/triage/pathways/${pathwayId}/complete_pathway/`),

  // -------------------------------------------------------------------------
  // Wellbeing Profile
  // -------------------------------------------------------------------------
  getMyWellbeingProfile: (): Promise<WellbeingProfile> =>
    apiClient.get('/api/triage/wellbeing/my_profile/'),

  getWellbeingProfile: (userId: string): Promise<WellbeingProfile> =>
    apiClient.get(`/api/triage/wellbeing/${userId}/`),

  triggerReassessment: (profileId: string): Promise<{ status: string }> =>
    apiClient.post(`/api/triage/wellbeing/${profileId}/trigger_reassessment/`),

  updateWellbeingMood: (mood_score: number, energy_level: number, stress_level: number): Promise<MoodUpdateResponse> =>
    apiClient.post('/api/triage/wellbeing/mood/', { mood_score, energy_level, stress_level }),

  updateWellbeingSleep: (average_sleep_hours: number): Promise<WellbeingProfile> =>
    apiClient.post('/api/triage/wellbeing/sleep/', { average_sleep_hours }),

  // -------------------------------------------------------------------------
  // Conversation Flags
  // -------------------------------------------------------------------------
  getFlags: (params?: { page?: number; page_size?: number; resolved?: boolean }): Promise<PaginatedResponse<ConversationFlag>> =>
    apiClient.get(buildUrl('/api/triage/flags/', params)),

  createFlag: (data: { user: string; flag_type: FlagType; reason: string; message_id?: string; room_id?: string }): Promise<ConversationFlag> =>
    apiClient.post('/api/triage/flags/', data),

  resolveFlag: (flagId: string): Promise<ConversationFlag> =>
    apiClient.post(`/api/triage/flags/${flagId}/resolve/`),

  // -------------------------------------------------------------------------
  // Crisis Events
  // -------------------------------------------------------------------------
  getCrisisEvents: (params?: { page?: number; page_size?: number; user?: string }): Promise<PaginatedResponse<CrisisEvent>> =>
    apiClient.get(buildUrl('/api/triage/crisis-events/', params)),

  // -------------------------------------------------------------------------
  // Emergency Contacts
  // -------------------------------------------------------------------------
  getEmergencyContacts: (): Promise<EmergencyContact[]> =>
    apiClient.get('/api/triage/emergency-contacts/'),

  addEmergencyContact: (data: Omit<EmergencyContact, 'id' | 'user' | 'created_at' | 'updated_at'>): Promise<EmergencyContact> =>
    apiClient.post('/api/triage/emergency-contacts/', data),

  createEmergencyContact: (data: Omit<EmergencyContact, 'id' | 'user' | 'created_at' | 'updated_at'>): Promise<EmergencyContact> =>
    apiClient.post('/api/triage/emergency-contacts/', data),

  updateEmergencyContact: (id: string, data: Partial<EmergencyContact>): Promise<EmergencyContact> =>
    apiClient.patch(`/api/triage/emergency-contacts/${id}/`, data),

  deleteEmergencyContact: (id: string): Promise<void> =>
    apiClient.delete(`/api/triage/emergency-contacts/${id}/`),

  setPrimaryContact: (id: string): Promise<EmergencyContact> =>
    apiClient.post(`/api/triage/emergency-contacts/${id}/set_primary/`, {}),

  setPrimaryEmergencyContact: (id: string): Promise<EmergencyContact> =>
    apiClient.post(`/api/triage/emergency-contacts/${id}/set_primary/`, {}),
};