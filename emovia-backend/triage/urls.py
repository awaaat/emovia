"""
triage/urls.py
"""
from django.urls import path, include
from rest_framework.routers import DefaultRouter

from triage.views import (
    TriageAssessmentViewSet,
    IntakeAssessmentViewSet,
    SafetyCheckViewSet,
    SafetyPlanViewSet,
    EscalationViewSet,
    FollowUpTaskViewSet,
    RoutingDecisionViewSet,
    EscalationRuleViewSet,
    PathwayViewSet,
    WellbeingProfileViewSet,
    ConversationFlagViewSet,
    EmergencyContactViewSet,
)

app_name = "triage"

router = DefaultRouter()
router.register(r'assessments', TriageAssessmentViewSet, basename='triage-assessment')
router.register(r'intake', IntakeAssessmentViewSet, basename='triage-intake')
router.register(r'safety-checks', SafetyCheckViewSet, basename='triage-safety-check')
router.register(r'safety-plans', SafetyPlanViewSet, basename='triage-safety-plan')
router.register(r'escalations', EscalationViewSet, basename='triage-escalation')
router.register(r'follow-up-tasks', FollowUpTaskViewSet, basename='triage-follow-up')
router.register(r'routing-decisions', RoutingDecisionViewSet, basename='triage-routing')
router.register(r'escalation-rules', EscalationRuleViewSet, basename='triage-escalation-rule')
router.register(r'pathways', PathwayViewSet, basename='triage-pathway')
router.register(r'wellbeing', WellbeingProfileViewSet, basename='triage-wellbeing')
router.register(r'flags', ConversationFlagViewSet, basename='triage-flag')
router.register(r'emergency-contacts', EmergencyContactViewSet, basename='triage-emergency-contact')

urlpatterns = [
    path('', include(router.urls)),
]