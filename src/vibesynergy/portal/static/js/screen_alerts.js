// The warnings that appear at the top of the screen, also after you closed them there:
// the same choice as the header (open warnings, and what happened in the last day), without
// the coach's daily note, which has its own place on the start page.

/** What makes a warning the same one: a new version or a new start is news again. */
export const alertKey = (a) => `${a.key}@${a.version || ""}@${a.since || a.at || ""}`.slice(-200);

/** Unread: not read by itself, and not before the moment everything was marked as read. The
 * server's notices follow the same rule (``query/inbox.py``). */
export function isUnread(item, marks) {
  if (marks?.read?.includes(item.key)) return false;
  const moment = Date.parse(item.at || "");
  return Number.isNaN(moment) || !marks?.seen_at || moment > Date.parse(marks.seen_at);
}

// These have a line of their own under Waiting for you, made from the plan itself.
const OWN_LINE = new Set(["plan_conflict", "group_training", "garmin_delivery"]);

/** The warnings as the list shows them and the bell counts them. */
export const listedAlerts = (data, marks) =>
  screenAlerts(data)
    .filter((a) => !OWN_LINE.has(a.alertKind))
    .map((a) => ({ ...a, unread: isUnread(a, marks) }));

export function screenAlerts(data, now = Date.now()) {
  if (!data) return [];
  const dayAgo = now - 24 * 3600 * 1000;
  const seen = new Set();
  return [
    ...(data.open || []).filter((a) => a.level !== "info"),
    ...(data.recent || []).filter((e) => Date.parse(e.at) > dayAgo),
  ]
    .filter((a) => !String(a.key).startsWith("daily:") && a.kind !== "daily_coach" && a.text)
    .filter((a) => !seen.has(a.key) && seen.add(a.key))
    // A daily advice keeps its kind (#147): its text is made by the server from the advice.
    // alertKind lets a page that shows the same thing in its own way leave it out (#110).
    .map((a) => ({ key: alertKey(a), kind: "screen_alert", alertKind: a.kind, advice: a.kind === "advice", text: a.text, at: a.since || a.at, link: a.link || "#/dashboard" }));
}
