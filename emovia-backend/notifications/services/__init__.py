"""
notifications/services/__init__.py

Public API for the notifications service layer.

All other apps import FROM HERE — never from submodules directly.
This is the single stable import surface.

Usage
-----
  # Core dispatch
  from notifications.services import notify, notify_many

  # Event emitters (matching)
  from notifications.services import (
      on_match_found,
      on_match_accepted,
      on_match_declined,
      on_match_expired,
      on_match_queued,
  )

  # Event emitters (sessions)
  from notifications.services import (
      on_session_starting,
      on_session_completed,
      on_session_cancelled,
  )

  # Event emitters (messages / calls)
  from notifications.services import on_new_message, on_call_incoming, on_call_missed

  # Event emitters (peer pipeline)
  from notifications.services import (
      on_application_received,
      on_vetting_update,
      on_training_assigned,
      on_reconsent_required,
      on_feedback_reminder,
  )

  # User-facing helpers
  from notifications.services import (
      mark_read,
      mark_all_read,
      archive,
      get_unread_count,
      get_preferences,
      update_preference,
      register_push_token,
      remove_push_token,
  )
"""

# ── Core dispatch ─────────────────────────────────────────────────────────
from notifications.services.notification_service import (
    notify,
    notify_many,
    mark_read,
    mark_all_read,
    archive,
    get_unread_count,
    get_preferences,
    update_preference,
    register_push_token,
    remove_push_token,
)

# ── Event emitters ────────────────────────────────────────────────────────
from notifications.services.events import (
    # Matching
    on_match_found,
    on_match_accepted,
    on_match_declined,
    on_match_expired,
    on_match_queued,
    # Sessions
    on_session_starting,
    on_session_completed,
    on_session_cancelled,
    # Messages & Calls
    on_new_message,
    on_call_incoming,
    on_call_missed,
    # Peer pipeline
    on_application_received,
    on_vetting_update,
    on_training_assigned,
    on_reconsent_required,
    on_feedback_reminder,
)

__all__ = [
    # Core
    "notify",
    "notify_many",
    "mark_read",
    "mark_all_read",
    "archive",
    "get_unread_count",
    "get_preferences",
    "update_preference",
    "register_push_token",
    "remove_push_token",
    # Events — matching
    "on_match_found",
    "on_match_accepted",
    "on_match_declined",
    "on_match_expired",
    "on_match_queued",
    # Events — sessions
    "on_session_starting",
    "on_session_completed",
    "on_session_cancelled",
    # Events — messages / calls
    "on_new_message",
    "on_call_incoming",
    "on_call_missed",
    # Events — peer pipeline
    "on_application_received",
    "on_vetting_update",
    "on_training_assigned",
    "on_reconsent_required",
    "on_feedback_reminder",
]