import logging
from notifications.services.notification_service import notify
from notifications.models import NotificationType, NotificationPriority

logger = logging.getLogger(__name__)

def notify_escalation(escalation):
    # Notify all staff about new escalation
    from django.contrib.auth import get_user_model
    User = get_user_model()
    staff = User.objects.filter(is_staff=True, is_active=True)
    for user in staff:
        notify(
            recipient=user,
            notification_type=NotificationType.SYSTEM_ALERT,
            priority=NotificationPriority.URGENT,
            title="New escalation",
            body=f"Assessment {escalation.assessment_id} escalated.",
            channel_data={"escalation_id": str(escalation.id)},
        )

def notify_crisis(assessment):
    # Notify moderators about a crisis
    pass