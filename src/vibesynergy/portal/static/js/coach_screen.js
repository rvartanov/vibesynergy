// The coach screen (#1045): whether this device opens on it, and its small overview in plain
// words. Everything comes from the start page's own numbers, so it needs no AI coach.
import { addDays, hoursMinutes, isNum, shortDay, sportName } from "./format.js";
import { t } from "./i18n.js";
import { RECOVERY_ROWS, recoveryMeaning } from "./recovery_summary.js";

const KEY = "vibesynergy-coach-screen";
const STEADY = 1; // fitness points in a week that read as "steady"

export function coachScreenOn() {
  try {
    return localStorage.getItem(KEY) === "1";
  } catch {
    return false;
  }
}

export function keepCoachScreen(on) {
  try {
    if (on) localStorage.setItem(KEY, "1");
    else localStorage.removeItem(KEY);
  } catch {
    // a private window: it holds until the page closes
  }
}

const whole = (block) => (block && !block.error ? block : null);
const nameOf = (x) => {
  const name = x.title || sportName(x.sport) || t("Workout");
  return x.training_on ? t("{name} (workout moved to {date})", { name, date: shortDay(x.training_on) }) : name;
};
const names = (items) => items.map(nameOf).join(" + ");

/** The status: the first sentence of today's advice. */
export function statusLine(d) {
  const text = String(whole(d.advice)?.advice || whole(d.advice)?.headline || "").trim();
  return text.split(/(?<=[.!?])\s/)[0] || t("Today");
}

/** Recovery, fitness and sleep: a word each, with the question it asks and its page. */
export function facts(d) {
  const recovery = whole(d.recovery) || {};
  const signs = RECOVERY_ROWS.filter(([metric]) => recovery[metric]);
  const off = signs.filter(([metric]) => recoveryMeaning(metric, recovery[metric]).tone === "warning").length;
  const load = whole(d.load) || {};
  const change = isNum(load.ctl) && isNum(load.ctl_7d_ago) ? load.ctl - load.ctl_7d_ago : null;
  const fitness = change === null ? "–" : Math.abs(change) < STEADY ? t("Steady") : change > 0 ? t("Rising") : t("Falling");
  return [
    { id: "recovery", label: t("Recovery"), value: !signs.length ? "–" : off ? t("Pay attention") : t("Good"), ask: t("How is my recovery?"), show: "recovery", href: "#/recovery" },
    { id: "fitness", label: t("Fitness"), value: fitness, ask: t("How is my fitness developing?"), show: "form", href: "#/zones/form" },
    { id: "sleep", label: t("Sleep"), value: hoursMinutes(recovery["sleep.duration"]?.value), ask: t("How did I sleep?"), show: "sleep", href: "#/recovery?chart=sleep" },
  ];
}

/** Today's session and the next day with something on it. */
export function ahead(days, today) {
  const now = days.find((day) => day.date === today)?.items || [];
  const next = days.find((day) => day.date > today && day.items.length);
  const done = now.length > 0 && now.every((x) => x.status === "done" || x.status === "changed");
  const dayName = next && (next.date === addDays(today, 1) ? t("Tomorrow") : shortDay(next.date));
  return [
    { id: "today", label: t("Today"), value: now.length ? (done ? t("{name}: done", { name: names(now) }) : names(now)) : t("Nothing planned"), ask: t("What should I do today?"), href: "#/dashboard" },
    { id: "next", label: dayName || t("After that"), value: next ? names(next.items) : t("Nothing planned"), ask: t("What does my week look like?"), show: "week", href: "#/schedule?view=week" },
  ];
}

// The buttons under the chat: what fits this moment, the most useful first. The screen shows
// the first few that fit. `asked` holds what was used today: that one makes room for the next. `steps`: a first step is open.
export function suggestions({ d = {}, days = [], checkin = false, today, hour = 12, asked = [], steps = false }) {
  const now = days.find((day) => day.date === today)?.items || [];
  const open = now.find((x) => x.kind === "workout" && !["done", "changed", "missed"].includes(x.status));
  const done = (whole(d.completed)?.activities || []).filter((a) => !a.part_of).at(-1);
  const complaint = Array.isArray(d.injuries) ? d.injuries.find((x) => x.status !== "resolved") : null;
  const race = whole(d.plan)?.next_event;
  const soon = race?.date && race.date >= today && race.date <= addDays(today, 14);
  const next = days.find((day) => day.date === addDays(today, 1))?.items.length;
  const hard = ["amber", "red"].includes(whole(d.advice)?.view?.colour || whole(d.advice)?.level);
  const weekday = new Date(`${today}T12:00:00Z`).getUTCDay();
  const review = weekday === 1 || (weekday === 0 && hour >= 15);
  const doneName = done && (done.name || sportName(done.sport));
  const list = [
    !checkin && hour < 12 && { id: "checkin", label: t("Check-in") },
    done && { id: `done-${done.id}`, label: t("How did it go?"), ask: t("How did my workout “{name}” go?", { name: doneName }) },
    open && hard && { id: "easier", label: t("Make today easier"), ask: t("Make today's workout easier: {name}.", { name: names([open]) }) },
    open && { id: "session", label: t("Today's workout"), ask: t("How do I approach today's workout: {name}?", { name: names([open]) }) },
    !checkin && hour >= 12 && { id: "checkin", label: t("Check-in") },
    next && hour >= 17 && { id: "tomorrow", label: t("Tomorrow"), ask: t("What is planned for tomorrow, and how do I prepare?") },
    review && { id: "review", label: t("Look back"), ask: t("How did my past week go?") },
    soon && { id: "race", label: t("My race"), ask: t("How do I prepare for {name}?", { name: race.title }) },
    complaint && { id: `complaint-${complaint.id}`, label: t("My complaint"), ask: t("What can I do now about this complaint: {name}?", { name: complaint.title }) },
    steps && { id: "setup", label: t("First steps"), ask: t("Show the first steps"), show: "setup" },
    { id: "week", label: t("My week"), ask: t("What does my week look like?"), show: "week" },
    { id: "fitness", label: t("My fitness"), ask: t("How is my fitness developing?"), show: "form" },
    { id: "sleep", label: t("My sleep"), ask: t("How did I sleep?"), show: "sleep" },
  ];
  return list.filter((x) => x && !asked.includes(x.id));
}

const ASKED = "vibesynergy-coach-screen-asked";

/** What was asked from the buttons today, on this device. */
export function askedToday(today) {
  try {
    const kept = JSON.parse(localStorage.getItem(ASKED) || "{}");
    return kept.date === today ? kept.ids : [];
  } catch {
    return [];
  }
}

export function keepAsked(today, id) {
  try {
    localStorage.setItem(ASKED, JSON.stringify({ date: today, ids: [...askedToday(today), id] }));
  } catch {
    // a private window: the button stays
  }
}
