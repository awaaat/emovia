// src/hooks/useTriage.ts
// Comprehensive triage hook for crisis detection, safety planning,
// wellbeing monitoring, and care pathways.
//
// Features:
//   - Submit triage assessments (with risk detection)
//   - Manage safety plans (create, retrieve, version history)
//   - Manage emergency contacts
//   - Track wellbeing profile and mood
//   - Handle crisis events (log, retrieve)
//   - Manage care pathways and follow-up tasks
//   - Real-time risk flags for UI (e.g., show crisis modal)
//
// Usage:
//   const { submitAssessment, safetyPlan, emergencyContacts, ... } = useTriage();

import { useState, useCallback, useEffect } from 'react';
import { apiClient } from '../api/client';
import { useAuth } from '../contexts/AuthContext';

// ============================================================================
// Types (aligned with triage models)
// ============================================================================

export type RiskLevel = 'none' | 'low' | 'medium' | 'high' | 'critical';

export interface TriageAssessment {
  id: string;
  user: string;
  text_snippet?: string;      // write-only, not returned
  algorithmic_risk: RiskLevel;
  algorithmic_severity: number;
  confidence_score: number;
  risk_factors: string[];
  created_at: string;
  updated_at: string;
}

export interface CrisisEvent {
  id: string;
  user: string;
  assessment?: string;
  event_type: 'crisis_detected' | 'self_harm_risk' | 'suicide_risk' | 'emergency_contacted' | 'safety_plan_activated' | 'user_panic' | 'moderator_escalated';
  risk_level_at_time: RiskLevel;
  description: string;
  action_taken: string;
  external_ref: string;
  occurred_at: string;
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

export interface PathwayStep {
  id: string;
  pathway: string;
  order: number;
  intervention: string | null;
  status: 'pending' | 'in_progress' | 'completed' | 'skipped';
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

export interface FollowUpTask {
  id: string;
  user: string;
  title: string;
  description: string;
  due_date: string;
  status: 'pending' | 'completed' | 'overdue';
  completed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface SafetyCheck {
  id: string;
  user: string;
  check_type: string;
  result: string;
  notes: string;
  created_at: string;
}

export interface ConversationFlag {
  id: string;
  user: string;
  conversation_id: string;
  flag_type: string;
  severity: RiskLevel;
  resolved: boolean;
  created_at: string;
}

// ============================================================================
// Hook
// ============================================================================

interface UseTriageReturn {
  // Assessment
  submitAssessment: (textSnippet: string) => Promise<TriageAssessment>;
  getAssessments: () => Promise<TriageAssessment[]>;

  // Crisis events
  getCrisisEvents: () => Promise<CrisisEvent[]>;
  logCrisisEvent: (data: Partial<CrisisEvent>) => Promise<CrisisEvent>;

  // Safety plan
  safetyPlan: SafetyPlan | null;
  loadingSafetyPlan: boolean;
  createSafetyPlan: () => Promise<SafetyPlan>;
  updateSafetyPlanVersion: (versionData: Omit<SafetyPlanVersion, 'id' | 'plan' | 'version_number' | 'created_at'> & { planId: string }) => Promise<SafetyPlanVersion>;
  activateSafetyPlanVersion: (planId: string, versionId: string) => Promise<SafetyPlan>;

  // Emergency contacts
  emergencyContacts: EmergencyContact[];
  loadingContacts: boolean;
  addEmergencyContact: (contact: Omit<EmergencyContact, 'id' | 'user' | 'created_at' | 'updated_at'>) => Promise<EmergencyContact>;
  updateEmergencyContact: (id: string, updates: Partial<EmergencyContact>) => Promise<EmergencyContact>;
  deleteEmergencyContact: (id: string) => Promise<void>;
  setPrimaryContact: (id: string) => Promise<void>;

  // Wellbeing profile
  wellbeingProfile: WellbeingProfile | null;
  loadingProfile: boolean;
  refreshWellbeingProfile: () => Promise<void>;
  updateWellbeingMood: (moodScore: number, energyLevel?: number, stressLevel?: number) => Promise<WellbeingProfile>;

  // Pathways
  activePathway: Pathway | null;
  loadingPathway: boolean;
  getPathways: () => Promise<Pathway[]>;
  createPathway: (name: string, description?: string) => Promise<Pathway>;
  completePathwayStep: (stepId: string, notes?: string) => Promise<PathwayStep>;

  // Follow-up tasks
  followUpTasks: FollowUpTask[];
  loadingTasks: boolean;
  getFollowUpTasks: () => Promise<FollowUpTask[]>;
  completeFollowUpTask: (taskId: string) => Promise<void>;

  // Safety check
  performSafetyCheck: (checkType: string) => Promise<SafetyCheck>;

  // Flags
  getConversationFlags: (conversationId?: string) => Promise<ConversationFlag[]>;
  resolveFlag: (flagId: string) => Promise<void>;

  // UI helpers
  shouldShowCrisisModal: boolean;
  acknowledgeCrisisModal: () => void;
  riskLevel: RiskLevel;
}

export function useTriage(): UseTriageReturn {
  const { user } = useAuth();
  const [safetyPlan, setSafetyPlan] = useState<SafetyPlan | null>(null);
  const [loadingSafetyPlan, setLoadingSafetyPlan] = useState(false);
  const [emergencyContacts, setEmergencyContacts] = useState<EmergencyContact[]>([]);
  const [loadingContacts, setLoadingContacts] = useState(false);
  const [wellbeingProfile, setWellbeingProfile] = useState<WellbeingProfile | null>(null);
  const [loadingProfile, setLoadingProfile] = useState(false);
  const [activePathway, setActivePathway] = useState<Pathway | null>(null);
  const [loadingPathway, setLoadingPathway] = useState(false);
  const [followUpTasks, setFollowUpTasks] = useState<FollowUpTask[]>([]);
  const [loadingTasks, setLoadingTasks] = useState(false);
  const [riskLevel, setRiskLevel] = useState<RiskLevel>('none');
  const [crisisModalAcknowledged, setCrisisModalAcknowledged] = useState(false);

  // --------------------------------------------------------------------------
  // Assessment
  // --------------------------------------------------------------------------
  const submitAssessment = useCallback(async (textSnippet: string): Promise<TriageAssessment> => {
    const response = await apiClient.post<TriageAssessment>('/api/triage/assessments/', { text_snippet: textSnippet });
    // After assessment, refresh wellbeing profile (risk level may have changed)
    await refreshWellbeingProfile();
    return response;
  }, []);

  const getAssessments = useCallback(async (): Promise<TriageAssessment[]> => {
    return apiClient.get<TriageAssessment[]>('/api/triage/assessments/');
  }, []);

  // --------------------------------------------------------------------------
  // Crisis events
  // --------------------------------------------------------------------------
  const getCrisisEvents = useCallback(async (): Promise<CrisisEvent[]> => {
    return apiClient.get<CrisisEvent[]>('/api/triage/crisis-events/');
  }, []);

  const logCrisisEvent = useCallback(async (data: Partial<CrisisEvent>): Promise<CrisisEvent> => {
    const response = await apiClient.post<CrisisEvent>('/api/triage/crisis-events/', data);
    await refreshWellbeingProfile(); // crisis count may have increased
    return response;
  }, []);

  // --------------------------------------------------------------------------
  // Safety plan
  // --------------------------------------------------------------------------
  const fetchSafetyPlan = useCallback(async () => {
    if (!user) return;
    setLoadingSafetyPlan(true);
    try {
      const plan = await apiClient.get<SafetyPlan>('/api/triage/safety-plans/current/');
      setSafetyPlan(plan);
    } catch (error: any) {
      if (error.message?.includes('404')) {
        setSafetyPlan(null);
      } else {
        console.error('Failed to fetch safety plan:', error);
      }
    } finally {
      setLoadingSafetyPlan(false);
    }
  }, [user]);

  const createSafetyPlan = useCallback(async (): Promise<SafetyPlan> => {
    const newPlan = await apiClient.post<SafetyPlan>('/api/triage/safety-plans/', {});
    setSafetyPlan(newPlan);
    return newPlan;
  }, []);

  const updateSafetyPlanVersion = useCallback(async (versionData: Omit<SafetyPlanVersion, 'id' | 'plan' | 'version_number' | 'created_at'> & { planId: string }): Promise<SafetyPlanVersion> => {
    const { planId, ...data } = versionData;
    const version = await apiClient.post<SafetyPlanVersion>(`/api/triage/safety-plans/${planId}/versions/`, data);
    await fetchSafetyPlan(); // refresh to get new active version
    return version;
  }, [fetchSafetyPlan]);

  const activateSafetyPlanVersion = useCallback(async (planId: string, versionId: string): Promise<SafetyPlan> => {
    const updated = await apiClient.post<SafetyPlan>(`/api/triage/safety-plans/${planId}/activate/`, { version_id: versionId });
    setSafetyPlan(updated);
    return updated;
  }, []);

  // --------------------------------------------------------------------------
  // Emergency contacts
  // --------------------------------------------------------------------------
  const fetchEmergencyContacts = useCallback(async () => {
    if (!user) return;
    setLoadingContacts(true);
    try {
      const contacts = await apiClient.get<EmergencyContact[]>('/api/triage/emergency-contacts/');
      setEmergencyContacts(contacts);
    } catch (error) {
      console.error('Failed to fetch emergency contacts:', error);
    } finally {
      setLoadingContacts(false);
    }
  }, [user]);

  const addEmergencyContact = useCallback(async (contact: Omit<EmergencyContact, 'id' | 'user' | 'created_at' | 'updated_at'>): Promise<EmergencyContact> => {
    const newContact = await apiClient.post<EmergencyContact>('/api/triage/emergency-contacts/', contact);
    setEmergencyContacts(prev => [...prev, newContact]);
    return newContact;
  }, []);

  const updateEmergencyContact = useCallback(async (id: string, updates: Partial<EmergencyContact>): Promise<EmergencyContact> => {
    const updated = await apiClient.patch<EmergencyContact>(`/api/triage/emergency-contacts/${id}/`, updates);
    setEmergencyContacts(prev => prev.map(c => c.id === id ? updated : c));
    return updated;
  }, []);

  const deleteEmergencyContact = useCallback(async (id: string): Promise<void> => {
    await apiClient.delete(`/api/triage/emergency-contacts/${id}/`);
    setEmergencyContacts(prev => prev.filter(c => c.id !== id));
  }, []);

  const setPrimaryContact = useCallback(async (id: string): Promise<void> => {
    await apiClient.post(`/api/triage/emergency-contacts/${id}/set-primary/`, {});
    await fetchEmergencyContacts(); // refresh all contacts (primary flag changed)
  }, [fetchEmergencyContacts]);

  // --------------------------------------------------------------------------
  // Wellbeing profile
  // --------------------------------------------------------------------------
  const refreshWellbeingProfile = useCallback(async () => {
    if (!user) return;
    setLoadingProfile(true);
    try {
      const profile = await apiClient.get<WellbeingProfile>('/api/triage/wellbeing/profile/');
      setWellbeingProfile(profile);
      setRiskLevel(profile.risk_level);
    } catch (error) {
      console.error('Failed to fetch wellbeing profile:', error);
    } finally {
      setLoadingProfile(false);
    }
  }, [user]);

  const updateWellbeingMood = useCallback(async (moodScore: number, energyLevel?: number, stressLevel?: number): Promise<WellbeingProfile> => {
    const updated = await apiClient.patch<WellbeingProfile>('/api/triage/wellbeing/profile/', {
      current_mood_score: moodScore,
      energy_level: energyLevel,
      stress_level: stressLevel,
    });
    setWellbeingProfile(updated);
    setRiskLevel(updated.risk_level);
    return updated;
  }, []);

  // --------------------------------------------------------------------------
  // Pathways
  // --------------------------------------------------------------------------
  const fetchActivePathway = useCallback(async () => {
    if (!user) return;
    setLoadingPathway(true);
    try {
      const pathway = await apiClient.get<Pathway>('/api/triage/pathways/active/');
      setActivePathway(pathway);
    } catch (error: any) {
      if (error.message?.includes('404')) {
        setActivePathway(null);
      } else {
        console.error('Failed to fetch active pathway:', error);
      }
    } finally {
      setLoadingPathway(false);
    }
  }, [user]);

  const getPathways = useCallback(async (): Promise<Pathway[]> => {
    return apiClient.get<Pathway[]>('/api/triage/pathways/');
  }, []);

  const createPathway = useCallback(async (name: string, description?: string): Promise<Pathway> => {
    const newPathway = await apiClient.post<Pathway>('/api/triage/pathways/', { name, description });
    if (newPathway.is_active) {
      setActivePathway(newPathway);
    }
    return newPathway;
  }, []);

  const completePathwayStep = useCallback(async (stepId: string, notes?: string): Promise<PathwayStep> => {
    const updated = await apiClient.post<PathwayStep>(`/api/triage/pathway-steps/${stepId}/complete/`, { notes });
    // Refresh active pathway to get updated step statuses
    await fetchActivePathway();
    return updated;
  }, [fetchActivePathway]);

  // --------------------------------------------------------------------------
  // Follow-up tasks
  // --------------------------------------------------------------------------
  const fetchFollowUpTasks = useCallback(async () => {
    if (!user) return;
    setLoadingTasks(true);
    try {
      const tasks = await apiClient.get<FollowUpTask[]>('/api/triage/follow-up-tasks/');
      setFollowUpTasks(tasks);
    } catch (error) {
      console.error('Failed to fetch follow-up tasks:', error);
    } finally {
      setLoadingTasks(false);
    }
  }, [user]);

  const getFollowUpTasks = useCallback(async (): Promise<FollowUpTask[]> => {
    return apiClient.get<FollowUpTask[]>('/api/triage/follow-up-tasks/');
  }, []);

  const completeFollowUpTask = useCallback(async (taskId: string): Promise<void> => {
    await apiClient.post(`/api/triage/follow-up-tasks/${taskId}/complete/`, {});
    await fetchFollowUpTasks(); // refresh list
  }, [fetchFollowUpTasks]);

  // --------------------------------------------------------------------------
  // Safety check
  // --------------------------------------------------------------------------
  const performSafetyCheck = useCallback(async (checkType: string): Promise<SafetyCheck> => {
    return apiClient.post<SafetyCheck>('/api/triage/safety-checks/', { check_type: checkType });
  }, []);

  // --------------------------------------------------------------------------
  // Flags
  // --------------------------------------------------------------------------
  const getConversationFlags = useCallback(async (conversationId?: string): Promise<ConversationFlag[]> => {
    const url = conversationId ? `/api/triage/flags/?conversation_id=${conversationId}` : '/api/triage/flags/';
    return apiClient.get<ConversationFlag[]>(url);
  }, []);

  const resolveFlag = useCallback(async (flagId: string): Promise<void> => {
    await apiClient.post(`/api/triage/flags/${flagId}/resolve/`, {});
  }, []);

  // --------------------------------------------------------------------------
  // UI helpers (crisis modal)
  // --------------------------------------------------------------------------
  const shouldShowCrisisModal = riskLevel === 'critical' && !crisisModalAcknowledged;
  const acknowledgeCrisisModal = useCallback(() => {
    setCrisisModalAcknowledged(true);
  }, []);

  // Reset acknowledgment when risk level changes from critical
  useEffect(() => {
    if (riskLevel !== 'critical') {
      setCrisisModalAcknowledged(false);
    }
  }, [riskLevel]);

  // Auto-fetch data on mount
  useEffect(() => {
    if (user) {
      fetchSafetyPlan();
      fetchEmergencyContacts();
      refreshWellbeingProfile();
      fetchActivePathway();
      fetchFollowUpTasks();
    }
  }, [user, fetchSafetyPlan, fetchEmergencyContacts, refreshWellbeingProfile, fetchActivePathway, fetchFollowUpTasks]);

  return {
    // Assessment
    submitAssessment,
    getAssessments,
    // Crisis events
    getCrisisEvents,
    logCrisisEvent,
    // Safety plan
    safetyPlan,
    loadingSafetyPlan,
    createSafetyPlan,
    updateSafetyPlanVersion,
    activateSafetyPlanVersion,
    // Emergency contacts
    emergencyContacts,
    loadingContacts,
    addEmergencyContact,
    updateEmergencyContact,
    deleteEmergencyContact,
    setPrimaryContact,
    // Wellbeing profile
    wellbeingProfile,
    loadingProfile,
    refreshWellbeingProfile,
    updateWellbeingMood,
    // Pathways
    activePathway,
    loadingPathway,
    getPathways,
    createPathway,
    completePathwayStep,
    // Follow-up tasks
    followUpTasks,
    loadingTasks,
    getFollowUpTasks,
    completeFollowUpTask,
    // Safety check
    performSafetyCheck,
    // Flags
    getConversationFlags,
    resolveFlag,
    // UI helpers
    shouldShowCrisisModal,
    acknowledgeCrisisModal,
    riskLevel,
  };
}