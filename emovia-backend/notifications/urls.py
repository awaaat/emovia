"""
notifications/urls.py
"""
from django.urls import path

from notifications.views.views import (
    NotificationListView,
    NotificationDetailView,
    UnreadCountView,
    MarkReadView,
    ArchiveNotificationView,
    NotificationPreferencesView,
    BulkUpdatePreferencesView,
    PushTokenView,
)

app_name = "notifications"

urlpatterns = [
    # Inbox
    path("",                                   NotificationListView.as_view(),      name="list"),
    path("<uuid:notification_id>/",            NotificationDetailView.as_view(),    name="detail"),
    path("unread-count/",                      UnreadCountView.as_view(),           name="unread-count"),
    path("mark-read/",                         MarkReadView.as_view(),              name="mark-read"),
    path("<uuid:notification_id>/archive/",    ArchiveNotificationView.as_view(),   name="archive"),

    # Preferences
    path("preferences/",                       NotificationPreferencesView.as_view(),   name="preferences"),
    path("preferences/bulk/",                  BulkUpdatePreferencesView.as_view(),     name="preferences-bulk"),

    # Push tokens
    path("push-tokens/",                       PushTokenView.as_view(),             name="push-tokens"),
]