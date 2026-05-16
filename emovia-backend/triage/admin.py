"""
triage/admin.py

Django admin configuration for all triage models.
"""
from django.contrib import admin
from django.utils.translation import gettext_lazy as _
from .models import (
    TriageAssessment,
    CrisisEvent,
    SafetyPlan,
    SafetyPlanVersion,
    EmergencyContact,
    ModerationEscalation,
    FollowUpTask,
    TriageAuditLog,
    IntakeAssessment,
    RoutingDecision,
    EscalationRule,
    SafetyCheck,
    Intervention,
    Pathway,
    PathwayStep,
    WellbeingProfile,
    ConversationFlag,
)

# ---------------------------------------------------------------------------
# Inlines
# ---------------------------------------------------------------------------
class SafetyPlanVersionInline(admin.TabularInline):
    model = SafetyPlanVersion
    extra = 0
    fields = ['version_number', 'approved', 'created_at']
    readonly_fields = ['created_at']
    show_change_link = True


class PathwayStepInline(admin.TabularInline):
    model = PathwayStep
    extra = 0
    fields = ['order', 'intervention', 'status', 'due_at', 'completed_at']
    readonly_fields = ['completed_at']
    show_change_link = True


# ---------------------------------------------------------------------------
# Triage Assessment
# ---------------------------------------------------------------------------
@admin.register(TriageAssessment)
class TriageAssessmentAdmin(admin.ModelAdmin):
    list_display = [
        'id', 'user_email', 'trigger_source', 'effective_risk',
        'resolution_status', 'created_at',
    ]
    list_filter = [
        'algorithmic_risk', 'override_risk', 'resolution_status',
        'trigger_source', 'created_at',
    ]
    search_fields = ['user__email', 'trigger_event_id']
    readonly_fields = [
        'id', 'algorithmic_risk', 'algorithmic_severity',
        'confidence_score', 'risk_factors', 'created_at', 'updated_at',
    ]
    fieldsets = (
        (_('User & Context'), {
            'fields': ('user', 'trigger_source', 'trigger_event_id', 'triggered_by'),
        }),
        (_('Input Data'), {
            'fields': ('text_snippet', 'mood_score', 'energy_level'),
        }),
        (_('Algorithmic Result'), {
            'fields': ('algorithmic_risk', 'algorithmic_severity', 'confidence_score', 'risk_factors'),
        }),
        (_('Human Override'), {
            'fields': ('override_risk', 'override_severity', 'override_reason', 'overridden_by', 'overridden_at'),
        }),
        (_('Resolution'), {
            'fields': ('resolution_status', 'resolved_at'),
        }),
        (_('Metadata'), {
            'fields': ('id', 'created_at', 'updated_at', 'soft_deleted_at'),
        }),
    )

    @admin.display(description=_('User email'), ordering='user__email')
    def user_email(self, obj):
        return obj.user.email if obj.user else None

    @admin.display(description=_('Effective Risk'), ordering='override_risk')
    def effective_risk(self, obj):
        return obj.effective_risk

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('user')


# ---------------------------------------------------------------------------
# Crisis Event
# ---------------------------------------------------------------------------
@admin.register(CrisisEvent)
class CrisisEventAdmin(admin.ModelAdmin):
    list_display = ['id', 'user_email', 'event_type', 'risk_level_at_time', 'occurred_at']
    list_filter = ['event_type', 'risk_level_at_time', 'occurred_at']
    search_fields = ['user__email', 'description']
    readonly_fields = ['id', 'created_at']
    fieldsets = (
        (_('Identity'), {
            'fields': ('user', 'assessment'),
        }),
        (_('Event Details'), {
            'fields': ('event_type', 'risk_level_at_time', 'description', 'action_taken', 'external_ref'),
        }),
        (_('Correction Chain'), {
            'fields': ('supersedes',),
        }),
        (_('Timestamps'), {
            'fields': ('occurred_at', 'created_at'),
        }),
    )

    @admin.display(description=_('User email'), ordering='user__email')
    def user_email(self, obj):
        return obj.user.email if obj.user else None

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('user', 'assessment')


# ---------------------------------------------------------------------------
# Safety Plan
# ---------------------------------------------------------------------------
@admin.register(SafetyPlan)
class SafetyPlanAdmin(admin.ModelAdmin):
    list_display = ['id', 'user_email', 'active_version_number', 'is_archived', 'created_at']
    list_filter = ['is_archived', 'created_at']
    search_fields = ['user__email']
    readonly_fields = ['id', 'created_at', 'updated_at']
    inlines = [SafetyPlanVersionInline]
    fieldsets = (
        (_('Owner'), {
            'fields': ('user', 'created_by'),
        }),
        (_('Active Version'), {
            'fields': ('active_version',),
        }),
        (_('Status'), {
            'fields': ('is_archived',),
        }),
        (_('Timestamps'), {
            'fields': ('id', 'created_at', 'updated_at'),
        }),
    )

    @admin.display(description=_('User email'), ordering='user__email')
    def user_email(self, obj):
        return obj.user.email if obj.user else None

    @admin.display(description=_('Active Version'))
    def active_version_number(self, obj):
        return obj.active_version.version_number if obj.active_version else '—'

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('user', 'active_version')


@admin.register(SafetyPlanVersion)
class SafetyPlanVersionAdmin(admin.ModelAdmin):
    list_display = ['plan_id', 'version_number', 'approved', 'created_at']
    list_filter = ['approved', 'created_at']
    search_fields = ['plan__user__email']
    readonly_fields = ['created_at']

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('plan__user')


# ---------------------------------------------------------------------------
# Emergency Contact
# ---------------------------------------------------------------------------
@admin.register(EmergencyContact)
class EmergencyContactAdmin(admin.ModelAdmin):
    list_display = ['id', 'user_email', 'name', 'relationship', 'is_primary', 'created_at']
    list_filter = ['is_primary']
    search_fields = ['user__email', 'name']
    readonly_fields = ['id', 'created_at', 'updated_at']
    fieldsets = (
        (_('Owner'), {
            'fields': ('user',),
        }),
        (_('Contact Info'), {
            'fields': ('name', 'phone', 'relationship'),
        }),
        (_('Preferences'), {
            'fields': ('is_primary',),
        }),
        (_('Notes'), {
            'fields': ('notes',),
        }),
        (_('Metadata'), {
            'fields': ('id', 'created_at', 'updated_at'),
        }),
    )

    @admin.display(description=_('User email'), ordering='user__email')
    def user_email(self, obj):
        return obj.user.email if obj.user else None

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('user')


# ---------------------------------------------------------------------------
# Moderation Escalation
# ---------------------------------------------------------------------------
@admin.register(ModerationEscalation)
class ModerationEscalationAdmin(admin.ModelAdmin):
    list_display = ['id', 'assessment_id', 'status', 'moderator_email', 'created_at']
    list_filter = ['status', 'created_at']
    search_fields = ['assessment__user__email', 'moderator__email']
    readonly_fields = ['id', 'created_at']

    @admin.display(description=_('Moderator'), ordering='moderator__email')
    def moderator_email(self, obj):
        return obj.moderator.email if obj.moderator else None

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('assessment__user', 'moderator')


# ---------------------------------------------------------------------------
# Follow‑up Task
# ---------------------------------------------------------------------------
@admin.register(FollowUpTask)
class FollowUpTaskAdmin(admin.ModelAdmin):
    list_display = ['id', 'user_email', 'assigned_to_email', 'due_at', 'status']
    list_filter = ['status', 'due_at']
    search_fields = ['user__email', 'assigned_to__email']
    readonly_fields = ['id', 'created_at', 'updated_at']

    @admin.display(description=_('User email'), ordering='user__email')
    def user_email(self, obj):
        return obj.user.email if obj.user else None

    @admin.display(description=_('Assigned to'), ordering='assigned_to__email')
    def assigned_to_email(self, obj):
        return obj.assigned_to.email if obj.assigned_to else None

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('user', 'assigned_to')


# ---------------------------------------------------------------------------
# Intake Assessment
# ---------------------------------------------------------------------------
@admin.register(IntakeAssessment)
class IntakeAssessmentAdmin(admin.ModelAdmin):
    list_display = ['id', 'user_email', 'completed_at']
    list_filter = ['completed_at']
    search_fields = ['user__email']
    readonly_fields = ['completed_at', 'updated_at']
    fieldsets = (
        (_('User'), {
            'fields': ('user', 'conducted_by'),
        }),
        (_('Feelings'), {
            'fields': ('feeling_anxious', 'feeling_depressed', 'feeling_stressed',
                       'feeling_lonely', 'feeling_hopeless', 'feeling_angry'),
        }),
        (_('Risk Indicators'), {
            'fields': ('thoughts_self_harm', 'thoughts_suicide', 'has_plan', 'has_means'),
        }),
        (_('Support Needs'), {
            'fields': ('wants_peer_support', 'wants_professional_support', 'wants_crisis_resources',
                       'has_support_network', 'has_safety_plan'),
        }),
        (_('Notes'), {
            'fields': ('notes',),
        }),
        (_('Timestamps'), {
            'fields': ('completed_at', 'updated_at'),
        }),
    )

    @admin.display(description=_('User email'), ordering='user__email')
    def user_email(self, obj):
        return obj.user.email if obj.user else None

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('user')


# ---------------------------------------------------------------------------
# Routing Decision
# ---------------------------------------------------------------------------
@admin.register(RoutingDecision)
class RoutingDecisionAdmin(admin.ModelAdmin):
    list_display = ['id', 'assessment_id', 'route', 'is_automatic', 'created_at']
    list_filter = ['route', 'is_automatic', 'created_at']
    search_fields = ['assessment__user__email']
    readonly_fields = ['created_at', 'updated_at']

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('assessment')


# ---------------------------------------------------------------------------
# Escalation Rule
# ---------------------------------------------------------------------------
@admin.register(EscalationRule)
class EscalationRuleAdmin(admin.ModelAdmin):
    list_display = ['name', 'risk_level', 'severity', 'route_to', 'is_active', 'priority']
    list_filter = ['is_active', 'risk_level', 'route_to']
    search_fields = ['name', 'description']
    readonly_fields = ['created_at', 'updated_at']
    fieldsets = (
        (_('Rule Definition'), {
            'fields': ('name', 'description', 'is_active', 'priority'),
        }),
        (_('Conditions'), {
            'fields': ('risk_level', 'severity', 'require_peer_report',
                       'require_self_harm_signal', 'require_suicide_signal'),
        }),
        (_('Actions'), {
            'fields': ('route_to', 'create_crisis_event', 'notify_moderators',
                       'notify_emergency_contacts'),
        }),
        (_('Timestamps'), {
            'fields': ('created_at', 'updated_at'),
        }),
    )


# ---------------------------------------------------------------------------
# Safety Check
# ---------------------------------------------------------------------------
@admin.register(SafetyCheck)
class SafetyCheckAdmin(admin.ModelAdmin):
    list_display = ['id', 'room_id', 'user_email', 'risk_level', 'action_taken', 'created_at']
    list_filter = ['risk_level', 'action_taken', 'escalated', 'created_at']
    search_fields = ['user__email', 'room_id']
    readonly_fields = ['created_at']

    @admin.display(description=_('User email'), ordering='user__email')
    def user_email(self, obj):
        return obj.user.email if obj.user else None

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('user')


# ---------------------------------------------------------------------------
# Intervention
# ---------------------------------------------------------------------------
@admin.register(Intervention)
class InterventionAdmin(admin.ModelAdmin):
    list_display = ['id', 'user_email', 'intervention_type', 'is_completed', 'created_at']
    list_filter = ['intervention_type', 'is_completed', 'created_at']
    search_fields = ['user__email', 'description']
    readonly_fields = ['created_at', 'updated_at']

    @admin.display(description=_('User email'), ordering='user__email')
    def user_email(self, obj):
        return obj.user.email if obj.user else None

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('user')


# ---------------------------------------------------------------------------
# Pathway & Steps
# ---------------------------------------------------------------------------
@admin.register(Pathway)
class PathwayAdmin(admin.ModelAdmin):
    list_display = ['id', 'user_email', 'name', 'is_active', 'started_at']
    list_filter = ['is_active', 'started_at']
    search_fields = ['user__email', 'name']
    readonly_fields = ['started_at']
    inlines = [PathwayStepInline]

    @admin.display(description=_('User email'), ordering='user__email')
    def user_email(self, obj):
        return obj.user.email if obj.user else None

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('user')


@admin.register(PathwayStep)
class PathwayStepAdmin(admin.ModelAdmin):
    list_display = ['id', 'pathway_id', 'order', 'intervention_type', 'status', 'due_at']
    list_filter = ['status', 'due_at']
    readonly_fields = ['created_at', 'updated_at']

    @admin.display(description=_('Intervention type'))
    def intervention_type(self, obj):
        return obj.intervention.intervention_type if obj.intervention else '—'

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('pathway', 'intervention')


# ---------------------------------------------------------------------------
# Wellbeing Profile
# ---------------------------------------------------------------------------
@admin.register(WellbeingProfile)
class WellbeingProfileAdmin(admin.ModelAdmin):
    list_display = ['user_email', 'current_mood_score', 'risk_level', 'needs_reassessment', 'updated_at']
    list_filter = ['risk_level', 'needs_reassessment']
    search_fields = ['user__email']
    readonly_fields = ['updated_at']

    @admin.display(description=_('User email'), ordering='user__email')
    def user_email(self, obj):
        return obj.user.email if obj.user else None

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('user')


# ---------------------------------------------------------------------------
# Conversation Flag
# ---------------------------------------------------------------------------
@admin.register(ConversationFlag)
class ConversationFlagAdmin(admin.ModelAdmin):
    list_display = ['id', 'room_id', 'raised_by_email', 'reason', 'is_resolved', 'created_at']
    list_filter = ['reason', 'is_resolved', 'created_at']
    search_fields = ['raised_by__email', 'room_id', 'description']
    readonly_fields = ['created_at']

    @admin.display(description=_('Raised by'), ordering='raised_by__email')
    def raised_by_email(self, obj):
        return obj.raised_by.email if obj.raised_by else None

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('raised_by', 'resolved_by')


# ---------------------------------------------------------------------------
# Audit Log
# ---------------------------------------------------------------------------
@admin.register(TriageAuditLog)
class TriageAuditLogAdmin(admin.ModelAdmin):
    list_display = ['id', 'actor_email', 'action', 'target_type', 'target_id', 'created_at']
    list_filter = ['action', 'target_type', 'created_at']
    search_fields = ['actor__email', 'target_id']
    readonly_fields = ['id', 'created_at']

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description=_('Actor'), ordering='actor__email')
    def actor_email(self, obj):
        return obj.actor.email if obj.actor else 'system'