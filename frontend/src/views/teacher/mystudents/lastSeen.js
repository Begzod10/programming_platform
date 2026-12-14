/* «Oxirgi kirish»: when a student last used the platform. last_seen_at (any authenticated request,
 * stamped at most every 5 minutes) wins; last_login_at is the fallback. Both come only in the
 * teacher's own GET /groups/ and /flows/ rosters, and are empty for anyone not seen since this
 * shipped ("hech qachon"). */

export const lastSeenOf = (s) => (s && (s.last_seen_at || s.last_login_at)) || null;

// The backend sends tz-aware ISO strings from Postgres; a string with no offset is UTC.
export const parseServerTime = (value) => {
  if (!value) return null;
  const hasOffset = /([zZ]|[+-]\d{2}:?\d{2})$/.test(value);
  const d = new Date(hasOffset ? value : `${value}Z`);
  return Number.isNaN(d.getTime()) ? null : d;
};

const startOfDay = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();

export const lastSeenLabel = (value, now = new Date()) => {
  const d = parseServerTime(value);
  if (!d) return 'hech qachon';
  const days = Math.max(0, Math.round((startOfDay(now) - startOfDay(d)) / 86400000));
  if (days === 0) return 'bugun';
  if (days === 1) return 'kecha';
  return `${days} kun oldin`;
};

// Sort key: never seen → -Infinity, so ascending order puts never / oldest first.
export const lastSeenTime = (s) => {
  const d = parseServerTime(lastSeenOf(s));
  return d ? d.getTime() : -Infinity;
};
