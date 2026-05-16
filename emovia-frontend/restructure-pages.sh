#!/usr/bin/env bash
# Emovia pages restructure — moves only, no deletions
# Run from: /home/allan/Desktop/Emovia/emovia-frontend/src/pages

set -e
PAGES="$(pwd)"

echo "=== Starting restructure from: $PAGES ==="

# ─────────────────────────────────────────────
# 1. AUTH — merge Login + SignUp into Auth/
# ─────────────────────────────────────────────

echo "→ Auth: moving Login and SignUp under Auth/"

mkdir -p "$PAGES/Auth/Login"
mv "$PAGES/Login/Login.tsx"           "$PAGES/Auth/Login/Login.tsx"
mv "$PAGES/Login/Login.module.css"    "$PAGES/Auth/Login/Login.module.css"
rmdir "$PAGES/Login"

mkdir -p "$PAGES/Auth/SignUp"
mv "$PAGES/SignUp/SignUp.tsx"          "$PAGES/Auth/SignUp/SignUp.tsx"
mv "$PAGES/SignUp/SignUp.module.css"   "$PAGES/Auth/SignUp/SignUp.module.css"
rmdir "$PAGES/SignUp"

echo "→ Auth: wrapping flat auth files into subfolders"

mkdir -p "$PAGES/Auth/ResetPassword"
mv "$PAGES/Auth/ResetPassword.tsx"    "$PAGES/Auth/ResetPassword/ResetPassword.tsx"
touch "$PAGES/Auth/ResetPassword/ResetPassword.module.css"

mkdir -p "$PAGES/Auth/VerifyEmail"
mv "$PAGES/Auth/VerifyEmail.tsx"      "$PAGES/Auth/VerifyEmail/VerifyEmail.tsx"
mv "$PAGES/Auth/VerifyEmailPending.tsx" "$PAGES/Auth/VerifyEmail/VerifyEmailPending.tsx"
touch "$PAGES/Auth/VerifyEmail/VerifyEmail.module.css"

mkdir -p "$PAGES/Auth/SocialCallback"
mv "$PAGES/Auth/SocialCallback.tsx"   "$PAGES/Auth/SocialCallback/SocialCallback.tsx"
touch "$PAGES/Auth/SocialCallback/SocialCallback.module.css"

# ─────────────────────────────────────────────
# 2. DASHBOARD — wrap flat files into subfolders
# ─────────────────────────────────────────────

echo "→ Dashboard: wrapping flat files"

# Dashboard.tsx + Dashboard.module.css → Overview/
mkdir -p "$PAGES/Dashboard/Overview"
mv "$PAGES/Dashboard/Dashboard.tsx"        "$PAGES/Dashboard/Overview/Dashboard.tsx"
mv "$PAGES/Dashboard/Dashboard.module.css" "$PAGES/Dashboard/Overview/Dashboard.module.css"

mkdir -p "$PAGES/Dashboard/Calendar"
mv "$PAGES/Dashboard/Calendar.tsx"         "$PAGES/Dashboard/Calendar/Calendar.tsx"
touch "$PAGES/Dashboard/Calendar/Calendar.module.css"

mkdir -p "$PAGES/Dashboard/Sessions"
mv "$PAGES/Dashboard/Sessions.tsx"         "$PAGES/Dashboard/Sessions/Sessions.tsx"
touch "$PAGES/Dashboard/Sessions/Sessions.module.css"

mkdir -p "$PAGES/Dashboard/Settings"
mv "$PAGES/Dashboard/Settings.tsx"         "$PAGES/Dashboard/Settings/Settings.tsx"
touch "$PAGES/Dashboard/Settings/Settings.module.css"

mkdir -p "$PAGES/Dashboard/ReportContent"
mv "$PAGES/Dashboard/ReportContent.tsx"    "$PAGES/Dashboard/ReportContent/ReportContent.tsx"
touch "$PAGES/Dashboard/ReportContent/ReportContent.module.css"

# MatchQueue already has a css file alongside it
mkdir -p "$PAGES/Dashboard/MatchQueue"
mv "$PAGES/Dashboard/MatchQueue.tsx"       "$PAGES/Dashboard/MatchQueue/MatchQueue.tsx"
mv "$PAGES/Dashboard/MatchQueue.module.css" "$PAGES/Dashboard/MatchQueue/MatchQueue.module.css"

# Notifications already has a css file alongside it
mkdir -p "$PAGES/Dashboard/Notifications"
mv "$PAGES/Dashboard/Notifications.tsx"       "$PAGES/Dashboard/Notifications/Notifications.tsx"
mv "$PAGES/Dashboard/Notifications.module.css" "$PAGES/Dashboard/Notifications/Notifications.module.css"

# ─────────────────────────────────────────────
# 3. ADMIN — wrap flat files into subfolders
# ─────────────────────────────────────────────

echo "→ Admin: wrapping flat files"

# AdminDashboard + Admin.module.css → Overview/
mkdir -p "$PAGES/Admin/Overview"
mv "$PAGES/Admin/AdminDashboard.tsx"   "$PAGES/Admin/Overview/AdminDashboard.tsx"
mv "$PAGES/Admin/Admin.module.css"     "$PAGES/Admin/Overview/Admin.module.css"

mkdir -p "$PAGES/Admin/BadgeManagement"
mv "$PAGES/Admin/BadgeManagement.tsx"  "$PAGES/Admin/BadgeManagement/BadgeManagement.tsx"
touch "$PAGES/Admin/BadgeManagement/BadgeManagement.module.css"

mkdir -p "$PAGES/Admin/FlagDetail"
mv "$PAGES/Admin/FlagDetail.tsx"       "$PAGES/Admin/FlagDetail/FlagDetail.tsx"
touch "$PAGES/Admin/FlagDetail/FlagDetail.module.css"

mkdir -p "$PAGES/Admin/ModerationQueue"
mv "$PAGES/Admin/ModerationQueue.tsx"  "$PAGES/Admin/ModerationQueue/ModerationQueue.tsx"
touch "$PAGES/Admin/ModerationQueue/ModerationQueue.module.css"

# AI/TaskMonitor.tsx → AI/TaskMonitor/TaskMonitor.tsx
mkdir -p "$PAGES/Admin/AI/TaskMonitor"
mv "$PAGES/Admin/AI/TaskMonitor.tsx"   "$PAGES/Admin/AI/TaskMonitor/TaskMonitor.tsx"
touch "$PAGES/Admin/AI/TaskMonitor/TaskMonitor.module.css"

# ─────────────────────────────────────────────
# 4. PEER — wrap flat files into subfolders
# ─────────────────────────────────────────────

echo "→ Peer: wrapping flat files"

mkdir -p "$PAGES/Peer/ApplicationStatus"
mv "$PAGES/Peer/ApplicationStatus.tsx"        "$PAGES/Peer/ApplicationStatus/ApplicationStatus.tsx"
mv "$PAGES/Peer/ApplicationStatus.module.css" "$PAGES/Peer/ApplicationStatus/ApplicationStatus.module.css"

mkdir -p "$PAGES/Peer/Training"
mv "$PAGES/Peer/Training.tsx"        "$PAGES/Peer/Training/Training.tsx"
mv "$PAGES/Peer/Training.module.css" "$PAGES/Peer/Training/Training.module.css"

# ─────────────────────────────────────────────
# 5. ORG — wrap flat files into subfolders
# ─────────────────────────────────────────────

echo "→ Org: wrapping flat files"

mkdir -p "$PAGES/Org/OrgDashboard"
mv "$PAGES/Org/OrgDashboard.tsx"   "$PAGES/Org/OrgDashboard/OrgDashboard.tsx"
mv "$PAGES/Org/Org.module.css"     "$PAGES/Org/OrgDashboard/Org.module.css"
touch "$PAGES/Org/OrgDashboard/OrgDashboard.module.css"

mkdir -p "$PAGES/Org/OrgAnalytics"
mv "$PAGES/Org/OrgAnalytics.tsx"   "$PAGES/Org/OrgAnalytics/OrgAnalytics.tsx"
touch "$PAGES/Org/OrgAnalytics/OrgAnalytics.module.css"

mkdir -p "$PAGES/Org/OrgBilling"
mv "$PAGES/Org/OrgBilling.tsx"     "$PAGES/Org/OrgBilling/OrgBilling.tsx"
touch "$PAGES/Org/OrgBilling/OrgBilling.module.css"

mkdir -p "$PAGES/Org/OrgInvite"
mv "$PAGES/Org/OrgInvite.tsx"      "$PAGES/Org/OrgInvite/OrgInvite.tsx"
touch "$PAGES/Org/OrgInvite/OrgInvite.module.css"

mkdir -p "$PAGES/Org/OrgMembers"
mv "$PAGES/Org/OrgMembers.tsx"     "$PAGES/Org/OrgMembers/OrgMembers.tsx"
touch "$PAGES/Org/OrgMembers/OrgMembers.module.css"

mkdir -p "$PAGES/Org/OrgSettings"
mv "$PAGES/Org/OrgSettings.tsx"    "$PAGES/Org/OrgSettings/OrgSettings.tsx"
touch "$PAGES/Org/OrgSettings/OrgSettings.module.css"

# ─────────────────────────────────────────────
# 6. CAREERS — add missing tsx placeholder
# ─────────────────────────────────────────────

echo "→ Careers: css file exists — leaving as-is (add Careers.tsx when ready)"

# ─────────────────────────────────────────────
# DONE
# ─────────────────────────────────────────────

echo ""
echo "=== Restructure complete. Final tree: ==="
tree -L 5 "$PAGES"