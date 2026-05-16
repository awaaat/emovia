// src/App.tsx
// Main application routes – includes all dashboard, admin, peer, org, auth pages.
// Uses React Router v6 with nested routes and protected route wrapper.

import React from 'react';
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import { AuthProvider, useAuth } from './contexts/AuthContext';
import { NotificationProvider } from './contexts/NotificationContext';
import { RoomProvider } from './contexts/RoomContext';

// Public pages
import LandingPage from './pages/LandingPage/LandingPage';
import Login from './pages/Auth/Login/Login';
import SignUp from './pages/Auth/SignUp/SignUp';
import VerifyEmail from './pages/Auth/VerifyEmail/VerifyEmail';
import VerifyEmailPending from './pages/Auth/VerifyEmail/VerifyEmailPending';
import ResetPassword from './pages/Auth/ResetPassword/ResetPassword';
import SocialCallback from './pages/Auth/SocialCallback/SocialCallback';
import Careers from './pages/Careers/careers';
import Onboarding from './pages/Onboarding/Onboarding';

// Dashboard Layout and Overview
import DashboardLayout from './pages/Dashboard/DashboardLayout';
import DashboardOverview from './pages/Dashboard/Overview/Dashboard';

// Dashboard pages
import Calendar from './pages/Dashboard/Calendar/Calendar';
import Sessions from './pages/Dashboard/Sessions/Sessions';
import Profile from './pages/Dashboard/Profile/Profile';
import Settings from './pages/Dashboard/Settings/Settings';
import Notifications from './pages/Dashboard/Notifications/Notifications';
import MatchQueue from './pages/Dashboard/MatchQueue/MatchQueue';
import ReportContent from './pages/Dashboard/ReportContent/ReportContent';

// Journal pages
import Journal from './pages/Dashboard/Journal/Journal';
import JournalEntry from './pages/Dashboard/Journal/JournalEntry';
import JournalStats from './pages/Dashboard/Journal/JournalStats';
import MoodTracker from './pages/Dashboard/Journal/MoodTracker';

// Gamification pages
import Gamification from './pages/Dashboard/Gamification/Gamification';
import Badges from './pages/Dashboard/Gamification/Badges';
import Milestones from './pages/Dashboard/Gamification/Milestones';
import XPHistory from './pages/Dashboard/Gamification/XPHistory';

// Resources pages
import Resources from './pages/Dashboard/Resources/Resources';
import ResourceDetail from './pages/Dashboard/Resources/ResourceDetail';
import ResourceCollection from './pages/Dashboard/Resources/ResourceCollection';

// Billing pages
import Billing from './pages/Dashboard/Billing/Billing';
import PaymentMethods from './pages/Dashboard/Billing/PaymentMethods';
import InvoiceHistory from './pages/Dashboard/Billing/InvoiceHistory';
import SubscriptionPlan from './pages/Dashboard/Billing/SubscriptionPlan';

// Triage pages
import IntakeAssessment from './pages/Dashboard/Triage/IntakeAssessment';
import SafetyPlan from './pages/Dashboard/Triage/SafetyPlan';
import WellbeingCheck from './pages/Dashboard/Triage/WellbeingCheck';
import EmergencyContacts from './pages/Dashboard/Triage/EmergencyContacts';
import FollowUp from './pages/Dashboard/Triage/FollowUp';
import Pathway from './pages/Dashboard/Triage/Pathway';

// Peer pages
import ApplicationStatus from './pages/Peer/ApplicationStatus/ApplicationStatus';
import Training from './pages/Peer/Training/Training';
import PeerDashboard from './pages/Peer/Dashboard/PeerDashboard';
import PeerProfile from './pages/Peer/Dashboard/PeerProfile';
import PeerIncoming from './pages/Peer/Dashboard/PeerIncoming';
import PeerStats from './pages/Peer/Dashboard/PeerStats';
import PeerAvailability from './pages/Peer/Dashboard/PeerAvailability';

// Room pages
import Room from './pages/Room/Room';
import RoomClosed from './pages/Room/RoomClosed';

// Organization pages
import OrgDashboard from './pages/Org/OrgDashboard/OrgDashboard';
import OrgMembers from './pages/Org/OrgMembers/OrgMembers';
import OrgBilling from './pages/Org/OrgBilling/OrgBilling';
import OrgSettings from './pages/Org/OrgSettings/OrgSettings';
import OrgAnalytics from './pages/Org/OrgAnalytics/OrgAnalytics';
import OrgInvite from './pages/Org/OrgInvite/OrgInvite';

// Admin pages
import AdminDashboard from './pages/Admin/Overview/AdminDashboard';
import ModerationQueue from './pages/Admin/ModerationQueue/ModerationQueue';
import FlagDetail from './pages/Admin/FlagDetail/FlagDetail';
import BadgeManagement from './pages/Admin/BadgeManagement/BadgeManagement';
import PlatformOverview from './pages/Admin/Analytics/PlatformOverview';
import PeerFunnel from './pages/Admin/Analytics/PeerFunnel';
import ClientFunnel from './pages/Admin/Analytics/ClientFunnel';
import TopicTrends from './pages/Admin/Analytics/TopicTrends';
import RetentionCohort from './pages/Admin/Analytics/RetentionCohort';
import MatchQuality from './pages/Admin/Analytics/MatchQuality';
import TaskMonitor from './pages/Admin/AI/TaskMonitor/TaskMonitor';
import LicenseList from './pages/Admin/Licensing/LicenseList';
import LicenseDetail from './pages/Admin/Licensing/LicenseDetail';

// Import styles
import './styles/tokens.css';
import './styles/components.css';

// ============================================================================
// Protected Route wrapper
// ============================================================================
const ProtectedRoute: React.FC<{ children: React.ReactNode; allowedRoles?: ('client' | 'peer' | 'admin')[] }> = ({ children, allowedRoles }) => {
  const { isAuthenticated, isLoading, user } = useAuth();

  if (isLoading) {
    return <div className="loading-screen">Loading...</div>;
  }

  if (!isAuthenticated) {
    return <Navigate to="/login" replace />;
  }

  if (allowedRoles && user && !allowedRoles.includes(user.role)) {
    return <Navigate to="/dashboard" replace />;
  }

  return <>{children}</>;
};

// ============================================================================
// App Routes Component (defined inside to access auth context)
// ============================================================================
const AppRoutes = () => {
  const { user } = useAuth();

  return (
    <Routes>
      {/* Public routes */}
      <Route path="/" element={<LandingPage />} />
      <Route path="/login" element={<Login />} />
      <Route path="/signup" element={<SignUp />} />
      <Route path="/verify-email" element={<VerifyEmail />} />
      <Route path="/verify-email-pending" element={<VerifyEmailPending />} />
      <Route path="/reset-password" element={<ResetPassword />} />
      <Route path="/auth/social/:provider" element={<SocialCallback />} />
      <Route path="/careers" element={<Careers />} />

      {/* Client onboarding */}
      <Route path="/onboarding" element={
        <ProtectedRoute allowedRoles={['client']}>
          <Onboarding />
        </ProtectedRoute>
      } />

      {/* Dashboard routes with Layout */}
      <Route path="/dashboard" element={
        <ProtectedRoute>
          <DashboardLayout />
        </ProtectedRoute>
      }>
        <Route index element={<Navigate to="/dashboard/overview" replace />} />
        <Route path="overview" element={<DashboardOverview />} />
        <Route path="calendar" element={<Calendar />} />
        <Route path="sessions" element={<Sessions />} />
        <Route path="profile" element={<Profile />} />
        <Route path="settings" element={<Settings />} />
        <Route path="notifications" element={<Notifications />} />
        <Route path="match-queue" element={<MatchQueue />} />
        <Route path="report" element={<ReportContent />} />
        
        {/* Journal nested routes - FIXED: Added edit route with correct ordering */}
        <Route path="journal">
          <Route index element={<Journal />} />
          <Route path="stats" element={<JournalStats />} />
          <Route path="mood" element={<MoodTracker />} />
          <Route path="new" element={<JournalEntry />} />
          <Route path=":id/edit" element={<JournalEntry />} />
          <Route path=":id" element={<JournalEntry />} />
        </Route>

        {/* Gamification nested routes */}
        <Route path="gamification">
          <Route index element={<Gamification />} />
          <Route path="badges" element={<Badges />} />
          <Route path="milestones" element={<Milestones />} />
          <Route path="xp-history" element={<XPHistory />} />
        </Route>

        {/* Resources nested routes */}
        <Route path="resources">
          <Route index element={<Resources />} />
          <Route path="collections/:slug" element={<ResourceCollection />} />
          <Route path=":slug" element={<ResourceDetail />} />
        </Route>

        {/* Billing nested routes */}
        <Route path="billing">
          <Route index element={<Billing />} />
          <Route path="payment-methods" element={<PaymentMethods />} />
          <Route path="invoices" element={<InvoiceHistory />} />
          <Route path="plans" element={<SubscriptionPlan />} />
        </Route>

        {/* Triage nested routes - FIXED: wellbeing route points to WellbeingCheck */}
        <Route path="triage">
          <Route path="intake" element={<IntakeAssessment />} />
          <Route path="safety-plan" element={<SafetyPlan />} />
          <Route path="wellbeing" element={<WellbeingCheck />} />
          <Route path="emergency-contacts" element={<EmergencyContacts />} />
          <Route path="follow-up" element={<FollowUp />} />
          <Route path="pathway" element={<Pathway />} />
        </Route>
      </Route>

      {/* Peer-specific dashboard (wrapper that uses Peer components) */}
      <Route path="/peer/dashboard" element={
        <ProtectedRoute allowedRoles={['peer']}>
          <PeerDashboard />
        </ProtectedRoute>
      }>
        <Route index element={<PeerDashboard />} />
        <Route path="profile" element={<PeerProfile />} />
        <Route path="incoming" element={<PeerIncoming />} />
        <Route path="stats" element={<PeerStats />} />
        <Route path="availability" element={<PeerAvailability />} />
      </Route>

      {/* Peer status pages */}
      <Route path="/peer/application-status" element={
        <ProtectedRoute allowedRoles={['peer']}>
          <ApplicationStatus />
        </ProtectedRoute>
      } />
      <Route path="/peer/training" element={
        <ProtectedRoute allowedRoles={['peer']}>
          <Training />
        </ProtectedRoute>
      } />

      {/* Room routes */}
      <Route path="/room/:roomId" element={
        <ProtectedRoute>
          <RoomProvider>
            <Room />
          </RoomProvider>
        </ProtectedRoute>
      } />
      <Route path="/room/:roomId/closed" element={<RoomClosed />} />

      {/* Organization routes */}
      <Route path="/org/:slug" element={
        <ProtectedRoute>
          <Navigate to="/org/:slug/dashboard" replace />
        </ProtectedRoute>
      } />
      <Route path="/org/:slug/dashboard" element={
        <ProtectedRoute>
          <OrgDashboard />
        </ProtectedRoute>
      } />
      <Route path="/org/:slug/members" element={
        <ProtectedRoute>
          <OrgMembers />
        </ProtectedRoute>
      } />
      <Route path="/org/:slug/billing" element={
        <ProtectedRoute>
          <OrgBilling />
        </ProtectedRoute>
      } />
      <Route path="/org/:slug/settings" element={
        <ProtectedRoute>
          <OrgSettings />
        </ProtectedRoute>
      } />
      <Route path="/org/:slug/analytics" element={
        <ProtectedRoute>
          <OrgAnalytics />
        </ProtectedRoute>
      } />
      <Route path="/org/:slug/invite" element={
        <ProtectedRoute>
          <OrgInvite />
        </ProtectedRoute>
      } />

      {/* Admin routes */}
      <Route path="/admin" element={
        <ProtectedRoute allowedRoles={['admin']}>
          <AdminDashboard />
        </ProtectedRoute>
      } />
      <Route path="/admin/dashboard" element={
        <ProtectedRoute allowedRoles={['admin']}>
          <AdminDashboard />
        </ProtectedRoute>
      } />
      <Route path="/admin/moderation" element={
        <ProtectedRoute allowedRoles={['admin']}>
          <ModerationQueue />
        </ProtectedRoute>
      } />
      <Route path="/admin/flag/:id" element={
        <ProtectedRoute allowedRoles={['admin']}>
          <FlagDetail />
        </ProtectedRoute>
      } />
      <Route path="/admin/badges" element={
        <ProtectedRoute allowedRoles={['admin']}>
          <BadgeManagement />
        </ProtectedRoute>
      } />
      <Route path="/admin/analytics" element={
        <ProtectedRoute allowedRoles={['admin']}>
          <PlatformOverview />
        </ProtectedRoute>
      } />
      <Route path="/admin/analytics/peer-funnel" element={
        <ProtectedRoute allowedRoles={['admin']}>
          <PeerFunnel />
        </ProtectedRoute>
      } />
      <Route path="/admin/analytics/client-funnel" element={
        <ProtectedRoute allowedRoles={['admin']}>
          <ClientFunnel />
        </ProtectedRoute>
      } />
      <Route path="/admin/analytics/topics" element={
        <ProtectedRoute allowedRoles={['admin']}>
          <TopicTrends />
        </ProtectedRoute>
      } />
      <Route path="/admin/analytics/retention" element={
        <ProtectedRoute allowedRoles={['admin']}>
          <RetentionCohort />
        </ProtectedRoute>
      } />
      <Route path="/admin/analytics/match-quality" element={
        <ProtectedRoute allowedRoles={['admin']}>
          <MatchQuality />
        </ProtectedRoute>
      } />
      <Route path="/admin/ai/tasks" element={
        <ProtectedRoute allowedRoles={['admin']}>
          <TaskMonitor />
        </ProtectedRoute>
      } />
      <Route path="/admin/licenses" element={
        <ProtectedRoute allowedRoles={['admin']}>
          <LicenseList />
        </ProtectedRoute>
      } />
      <Route path="/admin/licenses/:id" element={
        <ProtectedRoute allowedRoles={['admin']}>
          <LicenseDetail />
        </ProtectedRoute>
      } />

      {/* Fallback 404 */}
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
};

// ============================================================================
// Main App Component
// ============================================================================
function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <NotificationProvider>
          <AppRoutes />
        </NotificationProvider>
      </AuthProvider>
    </BrowserRouter>
  );
}

export default App;