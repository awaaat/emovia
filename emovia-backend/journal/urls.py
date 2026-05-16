from django.urls import path, include
from rest_framework.routers import DefaultRouter
from journal.views import (
    JournalSettingsViewSet,
    JournalEntryViewSet,
    JournalTagViewSet,
    MoodLogViewSet,
    JournalStatsViewSet,
    JournalPromptViewSet,
    JournalStatsRootView,
    JournalStreakRootView,
)

app_name = 'journal'

router = DefaultRouter()
router.register(r'entries', JournalEntryViewSet, basename='journal-entry')
router.register(r'tags', JournalTagViewSet, basename='journal-tag')
router.register(r'moods', MoodLogViewSet, basename='journal-mood')
router.register(r'stats', JournalStatsViewSet, basename='journal-stats')
router.register(r'prompts', JournalPromptViewSet, basename='journal-prompt')

settings_list = JournalSettingsViewSet.as_view({'get': 'list', 'patch': 'partial_update'})

urlpatterns = [
    path('', include(router.urls)),
    path('settings/', settings_list, name='journal-settings'),
    path('stats/', JournalStatsRootView.as_view(), name='journal-stats-root'),
    path('streak/', JournalStreakRootView.as_view(), name='journal-streak-root'),
]