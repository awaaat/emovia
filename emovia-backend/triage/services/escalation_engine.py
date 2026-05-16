"""
triage/services/escalation_engine.py

Evaluates escalation rules against an assessment and triggers actions.
"""
from __future__ import annotations

import logging
from django.utils import timezone
from triage.models import EscalationRule, RiskLevel, CrisisEvent, ModerationEscalation, FollowUpTask
from triage.services.notification_hooks import notify_escalation

logger = logging.getLogger(__name__)

class EscalationEngine:

    @staticmethod
    def find_matching_rule(assessment):
        """
        Return the highest-priority active escalation rule that matches.
        """
        rules = EscalationRule.objects.filter(is_active=True).order_by('priority')
        for rule in rules:
            if EscalationEngine._rule_matches(rule, assessment):
                return rule
        return None

    @staticmethod
    def _rule_matches(rule, assessment):
        risk = assessment.effective_risk
        risk_values = RiskLevel.values()
        if risk not in risk_values:
            risk = RiskLevel.NONE
        if risk_values.index(risk) < risk_values.index(rule.risk_level):
            return False
        if rule.severity:
            sev = assessment.effective_severity
            if sev:
                sev_values = SeverityScale.values()
                if sev_values.index(sev) < sev_values.index(rule.severity):
                    return False
        if rule.require_peer_report and assessment.trigger_source != "peer_report":
            return False
        factors = assessment.risk_factors or []
        if rule.require_self_harm_signal and "self_harm" not in factors:
            return False
        if rule.require_suicide_signal and "suicide" not in factors:
            return False
        return True

    @staticmethod
    def execute_rule(rule, assessment):
        """Apply the rule's actions."""
        if rule.create_crisis_event:
            CrisisEvent.objects.create(
                user=assessment.user,
                assessment=assessment,
                event_type=CrisisEvent.EventType.CRISIS_DETECTED,
                risk_level_at_time=assessment.effective_risk,
                description=f"Rule '{rule.name}' triggered.",
                action_taken=f"Routed to {rule.route_to}",
            )
        if rule.notify_moderators:
            escalation = ModerationEscalation.objects.create(assessment=assessment)
            notify_escalation(escalation)
            # Create follow-up task
            FollowUpTask.objects.create(
                user=assessment.user,
                assessment=assessment,
                due_at=timezone.now() + timezone.timedelta(hours=1),
            )
        # Route is handled by routing engine after rule execution.