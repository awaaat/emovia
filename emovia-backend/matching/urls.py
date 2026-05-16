from django.urls import path
from .views import (
    AcceptMatchView,
    ClientQueueView,
    ClientSessionListView,
    JoinSessionView,
    MatchView,
    PeerSessionListView,
    SessionFeedbackView,
    SessionStatusView,
    CancelSessionView,        
)

app_name = "matching"

urlpatterns = [
    path("match/",                              MatchView.as_view(),             name="match"),
    path("sessions/<uuid:session_id>/",         SessionStatusView.as_view(),     name="session-status"),
    path("sessions/<uuid:session_id>/accept/",  AcceptMatchView.as_view(),       name="accept-match"),
    path("sessions/<uuid:session_id>/cancel/",  CancelSessionView.as_view(),     name="cancel-session"),   # <-- added
    path("client/queue/",                       ClientQueueView.as_view(),       name="client-queue"),
]

# These are for the sessions endpoints mounted at /api/sessions/
session_urlpatterns = [
    path("client/upcoming/",                    ClientSessionListView.as_view(),  name="client-sessions"),
    path("peer/upcoming/",                      PeerSessionListView.as_view(),    name="peer-sessions"),
    path("<uuid:session_id>/join/",             JoinSessionView.as_view(),        name="join-session"),
    path("<uuid:session_id>/feedback/",         SessionFeedbackView.as_view(),    name="session-feedback"),
]