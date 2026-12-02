/** Whether an open data page should reload now.

`refreshMin` is the Page refresh setting (Settings → System) in minutes. 0 means automatic reload is off,
including across midnight. The page checks about every `pollMs`. Reloading one check
before the setting keeps the wait inside that setting instead of one check past it.
A calendar-day change reloads at once while automatic reload is on. A hidden document
waits until it is visible again. A page with unsaved input (`dirty`, #266) never reloads by
itself, not even across midnight.
*/
export function shouldAutoRefresh({
  now,
  renderedAt,
  refreshMin,
  hidden,
  pageAllowed,
  dayChanged,
  dirty = false,
  pollMs = 15_000,
}) {
  if (!pageAllowed || hidden || !refreshMin || dirty) return false;
  if (dayChanged) return true;
  const boundMs = refreshMin * 60_000;
  const waitMs = Math.max(0, boundMs - pollMs);
  return now - renderedAt >= waitMs;
}

// Pages that show data reload by themselves while open (Settings → System; default every
// 5 minutes). Pages that are forms never do (#266): Settings, the plan builder and the race
// and event editor only refresh when you ask. The editor is a form inside Planning: while it
// is open or has input, the page holds (see dirty_forms.js).
const DATA_PAGES = new Set(["dashboard", "activities", "activity", "planning", "sleep", "body", "metrics", "data", "history"]);
const FORM_ROUTES = { planning: new Set(["builder"]) };

/** Whether the route `name` with `args` (after share-page mapping) may reload by itself. */
export function autoRefreshAllowed(name, args = []) {
  if (!DATA_PAGES.has(name)) return false;
  return !FORM_ROUTES[name]?.has(args[0]);
}

/** Calendar day YYYY-MM-DD in an IANA time zone. */
export function calendarDay(timeZone, now) {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(now);
  const pick = (type) => parts.find((part) => part.type === type)?.value ?? "";
  return `${pick("year")}-${pick("month")}-${pick("day")}`;
}
