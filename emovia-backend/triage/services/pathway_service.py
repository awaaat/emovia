"""
triage/services/pathway_service.py

Manages adaptive care pathways (sequences of interventions).
"""
from __future__ import annotations

import logging
from django.utils import timezone
from triage.models import Pathway, PathwayStep, Intervention

logger = logging.getLogger(__name__)

class PathwayService:

    @staticmethod
    def create_pathway(user, name, description="", created_by=None):
        pathway = Pathway.objects.create(
            user=user, name=name, description=description,
            created_by=created_by,
        )
        return pathway

    @staticmethod
    def add_step(pathway, intervention, order=None):
        if order is None:
            last = pathway.steps.order_by('-order').first()
            order = (last.order + 1) if last else 1
        step = PathwayStep.objects.create(
            pathway=pathway,
            order=order,
            intervention=intervention,
        )
        return step

    @staticmethod
    def complete_step(step_id):
        step = PathwayStep.objects.get(id=step_id)
        step.status = PathwayStep.StepStatus.COMPLETED
        step.completed_at = timezone.now()
        step.save(update_fields=["status", "completed_at"])

        # Check if all steps are done → complete pathway
        pathway = step.pathway
        if not pathway.steps.exclude(status=PathwayStep.StepStatus.COMPLETED).exists():
            pathway.complete()

    @staticmethod
    def get_active_pathways(user):
        return Pathway.objects.filter(user=user, is_active=True).prefetch_related('steps')