from rest_framework import serializers
from triage.models import (
    TriageAssessment, SafetyPlan, SafetyPlanVersion, CrisisEvent,
    IntakeAssessment, RoutingDecision, EscalationRule,
    SafetyCheck, Intervention, Pathway, PathwayStep,
    WellbeingProfile, ConversationFlag, ModerationEscalation, FollowUpTask,
    EmergencyContact,
)

class TriageAssessmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = TriageAssessment
        fields = '__all__'
        read_only_fields = [
            'id', 'algorithmic_risk', 'algorithmic_severity',
            'confidence_score', 'risk_factors', 'created_at', 'updated_at',
        ]
        extra_kwargs = {
            'text_snippet': {'write_only': True}
        }

class CrisisEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = CrisisEvent
        fields = '__all__'
        read_only_fields = ['id', 'created_at']

class SafetyPlanVersionSerializer(serializers.ModelSerializer):
    class Meta:
        model = SafetyPlanVersion
        fields = '__all__'

class SafetyPlanSerializer(serializers.ModelSerializer):
    active_version = SafetyPlanVersionSerializer(read_only=True)
    class Meta:
        model = SafetyPlan
        fields = ['id', 'user', 'active_version', 'is_archived', 'created_at']
        read_only_fields = ['id', 'created_at']

class IntakeAssessmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = IntakeAssessment
        fields = '__all__'
        read_only_fields = ['id', 'completed_at']

class RoutingDecisionSerializer(serializers.ModelSerializer):
    class Meta:
        model = RoutingDecision
        fields = '__all__'

class EscalationRuleSerializer(serializers.ModelSerializer):
    class Meta:
        model = EscalationRule
        fields = '__all__'

class SafetyCheckSerializer(serializers.ModelSerializer):
    class Meta:
        model = SafetyCheck
        fields = '__all__'
        read_only_fields = ['id', 'created_at']

class InterventionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Intervention
        fields = '__all__'
        read_only_fields = ['id', 'created_at', 'updated_at']

class PathwayStepSerializer(serializers.ModelSerializer):
    class Meta:
        model = PathwayStep
        fields = '__all__'

class PathwaySerializer(serializers.ModelSerializer):
    steps = PathwayStepSerializer(many=True, read_only=True)
    class Meta:
        model = Pathway
        fields = ['id', 'user', 'name', 'description', 'is_active', 'steps', 'started_at']
        read_only_fields = ['id', 'started_at']

class WellbeingProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = WellbeingProfile
        fields = '__all__'
        read_only_fields = ['user', 'updated_at']

class ConversationFlagSerializer(serializers.ModelSerializer):
    class Meta:
        model = ConversationFlag
        fields = '__all__'
        read_only_fields = ['id', 'created_at']

class ModerationEscalationSerializer(serializers.ModelSerializer):
    class Meta:
        model = ModerationEscalation
        fields = '__all__'
        read_only_fields = ['id', 'created_at']

class FollowUpTaskSerializer(serializers.ModelSerializer):
    class Meta:
        model = FollowUpTask
        fields = '__all__'
        read_only_fields = ['id', 'created_at', 'updated_at']

class EmergencyContactSerializer(serializers.ModelSerializer):
    class Meta:
        model = EmergencyContact
        fields = ['id', 'user', 'name', 'phone', 'relationship', 'is_primary', 'notes', 'created_at', 'updated_at']
        read_only_fields = ['id', 'user', 'created_at', 'updated_at']