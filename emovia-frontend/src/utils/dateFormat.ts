// src/utils/dateFormat.ts
// Centralized date/time formatting utilities.
// Uses the user's browser timezone and locale by default.
// For future: integrate user profile timezone from context.

/**
 * Format ISO datetime to a readable date string (e.g., "Jan 24, 2025")
 */
export const formatDate = (isoString: string): string => {
  const date = new Date(isoString);
  return new Intl.DateTimeFormat(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
  }).format(date);
};

/**
 * Format ISO datetime to a readable time string (e.g., "3:45 PM")
 */
export const formatTime = (isoString: string): string => {
  const date = new Date(isoString);
  return new Intl.DateTimeFormat(undefined, {
    hour: 'numeric',
    minute: '2-digit',
  }).format(date);
};

/**
 * Format ISO datetime to date + time (e.g., "Jan 24, 2025 · 3:45 PM")
 */
export const formatDateTime = (isoString: string): string => {
  return `${formatDate(isoString)} · ${formatTime(isoString)}`;
};

/**
 * Format duration in minutes to human readable string (e.g., "45 min")
 */
export const formatDuration = (minutes: number): string => {
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  const mins = minutes % 60;
  return mins ? `${hours}h ${mins}min` : `${hours}h`;
};

/**
 * Get relative time string (e.g., "2 hours ago", "just now")
 */
export const relativeTime = (isoString: string): string => {
  const now = new Date();
  const then = new Date(isoString);
  const diffMs = now.getTime() - then.getTime();
  const diffSec = Math.floor(diffMs / 1000);
  const diffMin = Math.floor(diffSec / 60);
  const diffHour = Math.floor(diffMin / 60);
  const diffDay = Math.floor(diffHour / 24);

  if (diffSec < 60) return 'just now';
  if (diffMin < 60) return `${diffMin} minute${diffMin === 1 ? '' : 's'} ago`;
  if (diffHour < 24) return `${diffHour} hour${diffHour === 1 ? '' : 's'} ago`;
  if (diffDay < 7) return `${diffDay} day${diffDay === 1 ? '' : 's'} ago`;
  return formatDate(isoString);
};

/**
 * Check if a datetime is today
 */
export const isToday = (isoString: string): boolean => {
  const date = new Date(isoString);
  const today = new Date();
  return (
    date.getDate() === today.getDate() &&
    date.getMonth() === today.getMonth() &&
    date.getFullYear() === today.getFullYear()
  );
};

/**
 * Check if a datetime is in the future (useful for upcoming sessions)
 */
export const isFuture = (isoString: string): boolean => {
  return new Date(isoString) > new Date();
};

/**
 * Get month name from index (0-11)
 */
export const getMonthName = (month: number, short = true): string => {
  return new Intl.DateTimeFormat(undefined, { month: short ? 'short' : 'long' }).format(new Date(2000, month));
};

/**
 * Get weekday name from index (0-6, Sunday=0)
 */
export const getWeekdayName = (day: number, short = true): string => {
  return new Intl.DateTimeFormat(undefined, { weekday: short ? 'short' : 'long' }).format(new Date(2000, 0, day + 2));
};