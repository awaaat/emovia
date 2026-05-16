"""
triage/views.py

Complete API views for the triage app.
All endpoints for assessment, intake, safety checks, safety plans,
escalations, routing rules, pathways, wellbeing profiles, and flags.
"""
from rest_framework import viewsets, mixins, permissions, status
from rest_framework.decorators import action
from rest_framework.response import Response
from django.shortcuts import get_object_or_404
from django.utils import timezone
import logging

from triage.models import (
    TriageAssessment,
    TriggerSource,
    RiskLevel,
    SafetyPlan,
    SafetyPlanVersion,
    CrisisEvent,
    IntakeAssessment,
    RoutingDecision,
    EscalationRule,
    SafetyCheck,
    Intervention,
    Pathway,
    PathwayStep,
    WellbeingProfile,
    ConversationFlag,
    ModerationEscalation,
    FollowUpTask,
    EmergencyContact,
)

from triage.serializers import (
    TriageAssessmentSerializer,
    SafetyPlanSerializer,
    SafetyPlanVersionSerializer,
    CrisisEventSerializer,
    IntakeAssessmentSerializer,
    RoutingDecisionSerializer,
    EscalationRuleSerializer,
    SafetyCheckSerializer,
    InterventionSerializer,
    PathwaySerializer,
    PathwayStepSerializer,
    WellbeingProfileSerializer,
    ConversationFlagSerializer,
    ModerationEscalationSerializer,
    FollowUpTaskSerializer,
    EmergencyContactSerializer,
)

from triage.services.assessment_engine import AssessmentEngine
from triage.services.routing_engine import RoutingEngine
from triage.services.recommendation_engine import RecommendationEngine
from triage.services.wellbeing_service import WellbeingService
from triage.services.intake_service import IntakeService
from triage.services.safety_engine import SafetyEngine
from triage.services.safety_check_service import SafetyCheckService
from triage.services.pathway_service import PathwayService
from triage.services.escalation_engine import EscalationEngine

logger = logging.getLogger(__name__)


# ----------------------------------------------------------------------
# Triage Assessment
# ----------------------------------------------------------------------
class TriageAssessmentViewSet(viewsets.ModelViewSet):
    """Full CRUD + override, resolve, routing, recommendations."""
    serializer_class = TriageAssessmentSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        qs = TriageAssessment.objects.filter(
            soft_deleted_at__isnull=True
        ).select_related('user', 'triggered_by', 'overridden_by')
        if not self.request.user.is_staff:
            qs = qs.filter(user=self.request.user)
        return qs

    def perform_create(self, serializer):
        if not self.request.user.is_staff:
            raise permissions.PermissionDenied("Only staff can manually create assessments.")
        instance = serializer.save(
            triggered_by=self.request.user,
            trigger_source=TriggerSource.MODERATOR,
        )
        AssessmentEngine.create_assessment(
            user=instance.user,
            trigger_source=instance.trigger_source,
            triggered_by=instance.triggered_by,
            text_snippet=instance.text_snippet,
            mood_score=instance.mood_score,
            energy_level=instance.energy_level,
        )

    @action(detail=True, methods=['post'], permission_classes=[permissions.IsAdminUser])
    def override(self, request, pk=None):
        assessment = self.get_object()
        new_risk = request.data.get('risk')
        new_severity = request.data.get('severity')
        reason = request.data.get('reason', '')
        if new_risk and new_risk not in dict(RiskLevel.choices):
            return Response({'error': 'Invalid risk level.'}, status=status.HTTP_400_BAD_REQUEST)
        updated = AssessmentEngine.apply_override(
            assessment_id=assessment.id,
            moderator=request.user,
            new_risk=new_risk,
            new_severity=new_severity,
            reason=reason,
        )
        return Response(TriageAssessmentSerializer(updated).data)

    @action(detail=True, methods=['post'])
    def resolve(self, request, pk=None):
        assessment = self.get_object()
        resolution = request.data.get('status', 'resolved')
        if resolution not in ('resolved', 'routed'):
            return Response({'error': 'Invalid resolution status.'}, status=status.HTTP_400_BAD_REQUEST)
        assessment.resolve(resolution)
        return Response(TriageAssessmentSerializer(assessment).data)

    @action(detail=True, methods=['get'])
    def routing(self, request, pk=None):
        assessment = self.get_object()
        decision = RoutingEngine.route_assessment(assessment, force=True)
        if decision is None:
            return Response({'error': 'Routing failed.'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
        return Response(RoutingDecisionSerializer(decision).data)

    @action(detail=True, methods=['get'])
    def recommendations(self, request, pk=None):
        assessment = self.get_object()
        interventions = RecommendationEngine.generate_recommendations(assessment)
        return Response(InterventionSerializer(interventions, many=True).data)

    @action(detail=False, methods=['get'])
    def my_assessments(self, request):
        qs = self.get_queryset().filter(user=request.user)
        page = self.paginate_queryset(qs)
        if page is not None:
            serializer = self.get_serializer(page, many=True)
            return self.get_paginated_response(serializer.data)
        serializer = self.get_serializer(qs, many=True)
        return Response(serializer.data)


# ----------------------------------------------------------------------
# Intake Assessment
# ----------------------------------------------------------------------
class IntakeAssessmentViewSet(viewsets.ModelViewSet):
    serializer_class = IntakeAssessmentSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        qs = IntakeAssessment.objects.select_related('user', 'conducted_by')
        if self.request.user.is_staff:
            return qs
        return qs.filter(user=self.request.user)

    def perform_create(self, serializer):
        serializer.save(conducted_by=self.request.user)
        IntakeService.process_intake(
            user=self.request.user,
            data=serializer.validated_data,
            conducted_by=self.request.user,
        )


# ----------------------------------------------------------------------
# Safety Check (real-time message analysis)
# ----------------------------------------------------------------------
class SafetyCheckViewSet(viewsets.ModelViewSet):
    queryset = SafetyCheck.objects.all()
    serializer_class = SafetyCheckSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        qs = super().get_queryset()
        if not self.request.user.is_staff:
            qs = qs.filter(user=self.request.user)
        return qs

    def perform_create(self, serializer):
        instance = serializer.save(user=self.request.user)
        SafetyCheckService.check_message(
            room_id=instance.room_id,
            message_id=instance.message_id,
            user=instance.user,
            text=instance.text_checked,
        )


# ----------------------------------------------------------------------
# Safety Plan
# ----------------------------------------------------------------------
class SafetyPlanViewSet(viewsets.ModelViewSet):
    queryset = SafetyPlan.objects.filter(is_archived=False).select_related(
        'active_version', 'user', 'created_by'
    )
    serializer_class = SafetyPlanSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        qs = super().get_queryset()
        if not self.request.user.is_staff:
            qs = qs.filter(user=self.request.user)
        return qs

    def perform_create(self, serializer):
        """
        Clients create their own safety plan.
        Staff can create plans on behalf of other users by passing a user_id.
        """
        if self.request.user.is_staff:
            user_id = self.request.data.get('user')
            if user_id and user_id != 'me':
                from django.contrib.auth import get_user_model
                User = get_user_model()
                user = get_object_or_404(User, pk=user_id)
            else:
                user = self.request.user
        else:
            # Clients always create for themselves
            user = self.request.user

        # Create the plan
        plan = SafetyPlan.objects.create(
            user=user,
            created_by=self.request.user,
        )

        # If any content fields were sent, create the first version immediately
        plan_fields = {}
        for field in ['warning_signs', 'coping_strategies', 'people_places',
                      'professionals', 'environment_safety', 'reasons_to_live']:
            if field in self.request.data:
                plan_fields[field] = self.request.data[field]

        if plan_fields:
            version = SafetyPlanVersion.objects.create(
                plan=plan,
                version_number=1,
                created_by=self.request.user,
                **plan_fields,
            )
            plan.active_version = version
            plan.save(update_fields=['active_version'])

        serializer.instance = plan

    @action(detail=True, methods=['post'])
    def new_version(self, request, pk=None):
        """Add a new version to an existing safety plan."""
        plan = self.get_object()

        plan_fields = {}
        for field in ['warning_signs', 'coping_strategies', 'people_places',
                      'professionals', 'environment_safety', 'reasons_to_live']:
            if field in request.data:
                plan_fields[field] = request.data[field]

        # Get next version number
        last_version = plan.versions.order_by('-version_number').first()
        next_number = (last_version.version_number + 1) if last_version else 1

        version = SafetyPlanVersion.objects.create(
            plan=plan,
            version_number=next_number,
            created_by=request.user,
            **plan_fields,
        )
        plan.active_version = version
        plan.save(update_fields=['active_version'])

        return Response(SafetyPlanSerializer(plan).data)

    @action(detail=True, methods=['post'])
    def archive(self, request, pk=None):
        plan = self.get_object()
        plan.is_archived = True
        plan.save(update_fields=['is_archived'])
        return Response({'status': 'archived'})

    @action(detail=True, methods=['get'])
    def versions(self, request, pk=None):
        plan = self.get_object()
        versions = plan.versions.order_by('-version_number')
        serializer = SafetyPlanVersionSerializer(versions, many=True)
        return Response(serializer.data)


# ----------------------------------------------------------------------
# Moderation Escalation
# ----------------------------------------------------------------------
class EscalationViewSet(viewsets.ModelViewSet):
    queryset = ModerationEscalation.objects.select_related(
        'assessment', 'crisis_event', 'moderator'
    )
    serializer_class = ModerationEscalationSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        qs = super().get_queryset()
        if not self.request.user.is_staff:
            return qs.none()
        return qs

    @action(detail=True, methods=['post'])
    def acknowledge(self, request, pk=None):
        escalation = self.get_object()
        if escalation.status != ModerationEscalation.EscalationStatus.PENDING:
            return Response(
                {'error': 'Already acknowledged or resolved.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        escalation.acknowledge(request.user)
        return Response(ModerationEscalationSerializer(escalation).data)

    @action(detail=True, methods=['post'])
    def resolve(self, request, pk=None):
        escalation = self.get_object()
        notes = request.data.get('notes', '')
        escalation.resolve(notes)
        FollowUpTask.objects.filter(
            assessment=escalation.assessment,
            status=FollowUpTask.FollowUpStatus.PENDING,
        ).update(status=FollowUpTask.FollowUpStatus.COMPLETED, completed_at=timezone.now())
        return Response(ModerationEscalationSerializer(escalation).data)


# ----------------------------------------------------------------------
# Follow-up Tasks
# ----------------------------------------------------------------------
class FollowUpTaskViewSet(viewsets.ModelViewSet):
    queryset = FollowUpTask.objects.select_related('user', 'assessment', 'assigned_to')
    serializer_class = FollowUpTaskSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        qs = super().get_queryset()
        if not self.request.user.is_staff:
            return qs.none()
        return qs

    @action(detail=True, methods=['post'])
    def complete(self, request, pk=None):
        task = self.get_object()
        task.complete(notes=request.data.get('notes', ''))
        return Response(FollowUpTaskSerializer(task).data)


# ----------------------------------------------------------------------
# Routing Decision
# ----------------------------------------------------------------------
class RoutingDecisionViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = RoutingDecision.objects.select_related('assessment')
    serializer_class = RoutingDecisionSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        qs = super().get_queryset()
        if not self.request.user.is_staff:
            qs = qs.filter(assessment__user=self.request.user)
        return qs


# ----------------------------------------------------------------------
# Escalation Rules (admin configuration)
# ----------------------------------------------------------------------
class EscalationRuleViewSet(viewsets.ModelViewSet):
    queryset = EscalationRule.objects.all()
    serializer_class = EscalationRuleSerializer
    permission_classes = [permissions.IsAdminUser]


# ----------------------------------------------------------------------
# Pathway
# ----------------------------------------------------------------------
class PathwayViewSet(viewsets.ModelViewSet):
    queryset = Pathway.objects.prefetch_related('steps').select_related('user', 'created_by')
    serializer_class = PathwaySerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        qs = super().get_queryset()
        if not self.request.user.is_staff:
            qs = qs.filter(user=self.request.user)
        return qs

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)

    @action(detail=True, methods=['post'])
    def add_step(self, request, pk=None):
        pathway = self.get_object()
        intervention_id = request.data.get('intervention_id')
        if not intervention_id:
            return Response({'error': 'intervention_id required'}, status=status.HTTP_400_BAD_REQUEST)
        intervention = get_object_or_404(Intervention, id=intervention_id)
        PathwayService.add_step(pathway, intervention)
        return Response(PathwaySerializer(pathway).data)

    @action(detail=True, methods=['post'], url_path='step/(?P<step_pk>[^/.]+)/complete')
    def complete_step(self, request, pk=None, step_pk=None):
        step = get_object_or_404(PathwayStep, id=step_pk, pathway_id=pk)
        PathwayService.complete_step(step.id)
        return Response({'status': 'completed'})

    @action(detail=True, methods=['post'])
    def skip_step(self, request, pk=None):
        step_id = request.data.get('step_id')
        if not step_id:
            return Response({'error': 'step_id required'}, status=status.HTTP_400_BAD_REQUEST)
        step = get_object_or_404(PathwayStep, id=step_id, pathway_id=pk)
        step.status = PathwayStep.StepStatus.SKIPPED
        step.save(update_fields=['status'])
        return Response({'status': 'skipped'})

    @action(detail=True, methods=['post'])
    def complete_pathway(self, request, pk=None):
        pathway = self.get_object()
        pathway.complete()
        return Response(PathwaySerializer(pathway).data)


# ----------------------------------------------------------------------
# Wellbeing Profile
# ----------------------------------------------------------------------
class WellbeingProfileViewSet(mixins.RetrieveModelMixin,
                              mixins.ListModelMixin,
                              viewsets.GenericViewSet):
    queryset = WellbeingProfile.objects.select_related('user')
    serializer_class = WellbeingProfileSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        qs = super().get_queryset()
        if not self.request.user.is_staff:
            qs = qs.filter(user=self.request.user)
        return qs

    @action(detail=False, methods=['get'])
    def my_profile(self, request):
        """Return the current user's wellbeing profile."""
        profile = WellbeingService.get_or_create_profile(request.user)
        return Response(self.get_serializer(profile).data)

    @action(detail=False, methods=['post'], url_path='mood')
    def update_mood(self, request):
        """
        Update mood, energy, and stress for the current user.
        Runs a lightweight triage assessment and returns recommendations.
        """
        profile = WellbeingService.get_or_create_profile(request.user)

        mood_score = request.data.get('mood_score')
        energy_level = request.data.get('energy_level')
        stress_level = request.data.get('stress_level')

        update_fields = ['updated_at']
        if mood_score is not None:
            profile.current_mood_score = int(mood_score)
            update_fields.append('current_mood_score')
        if energy_level is not None:
            profile.energy_level = int(energy_level)
            update_fields.append('energy_level')
        if stress_level is not None:
            profile.stress_level = int(stress_level)
            update_fields.append('stress_level')

        profile.save(update_fields=update_fields)

        # Run triage assessment — errors are non-fatal
        recommendations = []
        risk_level = profile.risk_level

        try:
            assessment = AssessmentEngine.create_assessment(
                user=request.user,
                trigger_source=TriggerSource.MOOD_LOG,
                mood_score=mood_score,
                energy_level=energy_level,
            )
            if assessment:
                recommendations = RecommendationEngine.generate_recommendations(assessment)
                risk_level = assessment.effective_risk
        except Exception as exc:
            logger.warning("Assessment engine failed during mood update: %s", exc)

        return Response({
            'profile': self.get_serializer(profile).data,
            'recommendations': InterventionSerializer(recommendations, many=True).data,
            'risk_level': risk_level,
            'message': 'Wellbeing check-in saved successfully',
        })

    @action(detail=False, methods=['post'], url_path='sleep')
    def update_sleep(self, request):
        """Update average sleep hours for the current user."""
        profile = WellbeingService.get_or_create_profile(request.user)

        sleep_hours = request.data.get('average_sleep_hours')
        if sleep_hours is None:
            return Response(
                {'error': 'average_sleep_hours is required.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        profile.average_sleep_hours = float(sleep_hours)
        profile.save(update_fields=['average_sleep_hours', 'updated_at'])
        return Response(self.get_serializer(profile).data)

    @action(detail=True, methods=['post'], permission_classes=[permissions.IsAdminUser])
    def trigger_reassessment(self, request, pk=None):
        """Staff can manually flag a user for reassessment."""
        profile = self.get_object()
        profile.needs_reassessment = True
        profile.save(update_fields=['needs_reassessment'])
        return Response({'status': 'reassessment flagged'})


# ----------------------------------------------------------------------
# Emergency Contacts
# ----------------------------------------------------------------------
class EmergencyContactViewSet(viewsets.ModelViewSet):
    """CRUD for a user's emergency contacts."""
    serializer_class = EmergencyContactSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return EmergencyContact.objects.filter(
            user=self.request.user
        ).order_by('-is_primary', 'name')

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)

    @action(detail=True, methods=['post'])
    def set_primary(self, request, pk=None):
        """Set this contact as the primary emergency contact."""
        contact = self.get_object()
        EmergencyContact.objects.filter(user=request.user, is_primary=True).update(is_primary=False)
        contact.is_primary = True
        contact.save(update_fields=['is_primary'])
        return Response(EmergencyContactSerializer(contact).data)


# ----------------------------------------------------------------------
# Conversation Flag
# ----------------------------------------------------------------------
class ConversationFlagViewSet(viewsets.ModelViewSet):
    queryset = ConversationFlag.objects.select_related('raised_by', 'resolved_by')
    serializer_class = ConversationFlagSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        qs = super().get_queryset()
        if not self.request.user.is_staff:
            qs = qs.filter(raised_by=self.request.user)
        return qs

    def perform_create(self, serializer):
        serializer.save(raised_by=self.request.user)

    @action(detail=True, methods=['post'])
    def resolve(self, request, pk=None):
        flag = self.get_object()
        if flag.is_resolved:
            return Response({'error': 'Flag already resolved.'}, status=status.HTTP_400_BAD_REQUEST)
        flag.is_resolved = True
        flag.resolved_by = request.user
        flag.resolved_at = timezone.now()
        flag.save(update_fields=['is_resolved', 'resolved_by', 'resolved_at'])
        return Response(ConversationFlagSerializer(flag).data)