#!/bin/bash
BASE=~/Desktop/Emovia/emovia-frontend/src

# Create all directories
mkdir -p $BASE/types
mkdir -p $BASE/utils
mkdir -p $BASE/hooks
mkdir -p $BASE/api
mkdir -p $BASE/contexts
mkdir -p $BASE/pages/Auth
mkdir -p $BASE/pages/Peer/Dashboard
mkdir -p $BASE/pages/Room
mkdir -p $BASE/pages/Dashboard/Journal
mkdir -p $BASE/pages/Dashboard/Gamification
mkdir -p $BASE/pages/Dashboard/Resources
mkdir -p $BASE/pages/Dashboard/Billing
mkdir -p $BASE/pages/Dashboard/Triage
mkdir -p $BASE/pages/Org
mkdir -p $BASE/pages/Admin/Analytics
mkdir -p $BASE/pages/Admin/AI
mkdir -p $BASE/pages/Admin/Licensing
mkdir -p $BASE/components

# Touch all files
touch $BASE/types/index.ts

touch $BASE/utils/dateFormat.ts
touch $BASE/utils/tokenRefresh.ts

touch $BASE/hooks/useWebSocket.ts
touch $BASE/hooks/useRoom.ts
touch $BASE/hooks/useNotifications.ts
touch $BASE/hooks/useTriage.ts

touch $BASE/api/rooms.ts
touch $BASE/api/journal.ts
touch $BASE/api/triage.ts
touch $BASE/api/notifications.ts
touch $BASE/api/gamification.ts
touch $BASE/api/resources.ts
touch $BASE/api/moderation.ts
touch $BASE/api/organizations.ts
touch $BASE/api/payments.ts

touch $BASE/contexts/NotificationContext.tsx
touch $BASE/contexts/RoomContext.tsx

touch $BASE/pages/Auth/VerifyEmailPending.tsx
touch $BASE/pages/Auth/VerifyEmail.tsx
touch $BASE/pages/Auth/ResetPassword.tsx
touch $BASE/pages/Auth/SocialCallback.tsx

touch $BASE/pages/Peer/ApplicationStatus.tsx
touch $BASE/pages/Peer/ApplicationStatus.module.css
touch $BASE/pages/Peer/Training.tsx
touch $BASE/pages/Peer/Training.module.css
touch $BASE/pages/Peer/Dashboard/PeerProfile.tsx
touch $BASE/pages/Peer/Dashboard/PeerIncoming.tsx
touch $BASE/pages/Peer/Dashboard/PeerStats.tsx
touch $BASE/pages/Peer/Dashboard/PeerAvailability.tsx
touch $BASE/pages/Peer/Dashboard/Peer.module.css

touch $BASE/pages/Room/Room.tsx
touch $BASE/pages/Room/RoomClosed.tsx
touch $BASE/pages/Room/Room.module.css

touch $BASE/pages/Dashboard/Notifications.tsx
touch $BASE/pages/Dashboard/Notifications.module.css
touch $BASE/pages/Dashboard/MatchQueue.tsx
touch $BASE/pages/Dashboard/MatchQueue.module.css
touch $BASE/pages/Dashboard/ReportContent.tsx

touch $BASE/pages/Dashboard/Journal/Journal.tsx
touch $BASE/pages/Dashboard/Journal/JournalEntry.tsx
touch $BASE/pages/Dashboard/Journal/JournalStats.tsx
touch $BASE/pages/Dashboard/Journal/MoodTracker.tsx
touch $BASE/pages/Dashboard/Journal/Journal.module.css

touch $BASE/pages/Dashboard/Gamification/Gamification.tsx
touch $BASE/pages/Dashboard/Gamification/Badges.tsx
touch $BASE/pages/Dashboard/Gamification/Milestones.tsx
touch $BASE/pages/Dashboard/Gamification/XPHistory.tsx
touch $BASE/pages/Dashboard/Gamification/Gamification.module.css

touch $BASE/pages/Dashboard/Resources/Resources.tsx
touch $BASE/pages/Dashboard/Resources/ResourceDetail.tsx
touch $BASE/pages/Dashboard/Resources/ResourceCollection.tsx
touch $BASE/pages/Dashboard/Resources/Resources.module.css

touch $BASE/pages/Dashboard/Billing/Billing.tsx
touch $BASE/pages/Dashboard/Billing/PaymentMethods.tsx
touch $BASE/pages/Dashboard/Billing/InvoiceHistory.tsx
touch $BASE/pages/Dashboard/Billing/SubscriptionPlan.tsx
touch $BASE/pages/Dashboard/Billing/Billing.module.css

touch $BASE/pages/Dashboard/Triage/IntakeAssessment.tsx
touch $BASE/pages/Dashboard/Triage/SafetyPlan.tsx
touch $BASE/pages/Dashboard/Triage/WellbeingCheck.tsx
touch $BASE/pages/Dashboard/Triage/EmergencyContacts.tsx
touch $BASE/pages/Dashboard/Triage/FollowUp.tsx
touch $BASE/pages/Dashboard/Triage/Pathway.tsx
touch $BASE/pages/Dashboard/Triage/Triage.module.css

touch $BASE/pages/Org/OrgDashboard.tsx
touch $BASE/pages/Org/OrgMembers.tsx
touch $BASE/pages/Org/OrgBilling.tsx
touch $BASE/pages/Org/OrgSettings.tsx
touch $BASE/pages/Org/OrgAnalytics.tsx
touch $BASE/pages/Org/OrgInvite.tsx
touch $BASE/pages/Org/Org.module.css

touch $BASE/pages/Admin/AdminDashboard.tsx
touch $BASE/pages/Admin/ModerationQueue.tsx
touch $BASE/pages/Admin/FlagDetail.tsx
touch $BASE/pages/Admin/BadgeManagement.tsx
touch $BASE/pages/Admin/Analytics/PlatformOverview.tsx
touch $BASE/pages/Admin/Analytics/PeerFunnel.tsx
touch $BASE/pages/Admin/Analytics/ClientFunnel.tsx
touch $BASE/pages/Admin/Analytics/TopicTrends.tsx
touch $BASE/pages/Admin/Analytics/RetentionCohort.tsx
touch $BASE/pages/Admin/Analytics/MatchQuality.tsx
touch $BASE/pages/Admin/Analytics/Analytics.module.css
touch $BASE/pages/Admin/AI/TaskMonitor.tsx
touch $BASE/pages/Admin/Licensing/LicenseList.tsx
touch $BASE/pages/Admin/Licensing/LicenseDetail.tsx
touch $BASE/pages/Admin/Licensing/Licensing.module.css
touch $BASE/pages/Admin/Admin.module.css

touch $BASE/components/CallControls.tsx
touch $BASE/components/CallControls.module.css
touch $BASE/components/TypingIndicator.tsx
touch $BASE/components/TypingIndicator.module.css
touch $BASE/components/MessageReceipt.tsx
touch $BASE/components/CrisisBanner.tsx
touch $BASE/components/CrisisBanner.module.css
touch $BASE/components/CrisisModal.tsx
touch $BASE/components/CrisisModal.module.css
touch $BASE/components/ResourceSuggestion.tsx
touch $BASE/components/ResourceSuggestion.module.css
touch $BASE/components/ReportButton.tsx
touch $BASE/components/ReportButton.module.css
touch $BASE/components/NotificationBell.tsx
touch $BASE/components/NotificationBell.module.css
touch $BASE/components/LevelBadge.tsx
touch $BASE/components/LevelBadge.module.css
touch $BASE/components/JournalPrompt.tsx
touch $BASE/components/AIReflectionStatus.tsx
touch $BASE/components/ResourceProgress.tsx
touch $BASE/components/ResourceProgress.module.css

echo "✅ Done. $(find $BASE -name '*.tsx' -o -name '*.ts' -o -name '*.css' | wc -l) files created."
find $BASE -type f | sort