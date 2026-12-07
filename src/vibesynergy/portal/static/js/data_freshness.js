// How fresh the data is, said once in the header line (#271): "Data from 21:40 · Garmin 7 h
// old · Refresh". The time is the newest successful sync of any source; a source that is
// further behind than STALE_HOURS is named with its age. Only the live sources count: an
// import or a calendar has no schedule to fall behind.
export const STALE_HOURS = 6;
export const LIVE_SOURCES = ["garmin", "withings", "strava", "intervals_icu"];

/**
 * `freshness` is the page's `meta.freshness` ({source: ISO time of its last good sync}).
 * Returns `{ newest, stale }`: the newest sync (an ISO time or null) and the most behind
 * live source over the limit, `{ source, hours }`, or null.
 */
export function dataFreshness(freshness, now = Date.now()) {
  const entries = Object.entries(freshness || {}).filter(([, at]) => at && !Number.isNaN(Date.parse(at)));
  if (!entries.length) return { newest: null, stale: null };
  const newest = entries.reduce((best, [, at]) => (Date.parse(at) > Date.parse(best) ? at : best), entries[0][1]);
  let stale = null;
  for (const [source, at] of entries) {
    if (!LIVE_SOURCES.includes(source)) continue;
    const hours = Math.floor((now - Date.parse(at)) / 3_600_000);
    if (hours >= STALE_HOURS && (!stale || hours > stale.hours)) stale = { source, hours };
  }
  return { newest, stale };
}
