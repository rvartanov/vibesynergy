// Repeating calendar items and the workout that goes with one (#424): the pattern in words,
// the workout's state in words, and the AI coach's requests, for the item sheet
// (calendar_item.js). The rule has the server's shape (query/race_series.py): byday as
// MO … SU, interval in weeks, until a date or none.
import { shortDay, userDate, weekdayName } from "./format.js";
import { N, t } from "./i18n.js";

export const CODES = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"];
export const SESSION_SPORT_LABELS = {
  run: N("Running"),
  trail: N("Trail running"),
  ride: N("Cycling"),
  swim: N("Swimming"),
  strength: N("Strength"),
  triathlon: N("Triathlon"),
  duathlon: N("Duathlon"),
  other: N("Other sport"),
};

/** The pattern in words: "Every Tuesday", "Every 2 weeks on Tue, Thu", "… until 30-06-2027";
 * "Does not repeat" without a rule. */
export function repeatText(rule) {
  if (!rule || !rule.byday?.length) return t("Does not repeat");
  const days = rule.byday.map((c) => CODES.indexOf(c)).filter((i) => i >= 0);
  const every = Number(rule.interval || 1);
  let text;
  if (every === 1 && days.length === 1) text = t("Every {day}", { day: weekdayName(days[0], { long: true }) });
  else {
    const names = days.map((i) => weekdayName(i)).join(", ");
    text = every === 1 ? t("Every week on {days}", { days: names }) : t("Every {n} weeks on {days}", { n: every, days: names });
  }
  return rule.until ? `${text} ${t("until {date}", { date: userDate(rule.until) })}` : text;
}

/** The workout's state in words: "Running · 60 min · not made yet". */
export function sessionText(session) {
  if (!session) return t("None");
  const parts = [t(SESSION_SPORT_LABELS[session.sport] || session.sport), t("{n} min", { n: session.duration_min })];
  if (session.state === "empty") parts.push(t("not made yet"));
  else if (session.state === "filled") parts.push(t("made"));
  return parts.join(" · ");
}

/** The words for the AI coach to make the workout of an event on its date (not sent). */
export function askCoachText(item) {
  const s = item.session || {};
  return t("Make the workout for {name} on {date}: {sport}, {minutes} minutes.", {
    name: item.name,
    date: shortDay(item.date),
    sport: t(SESSION_SPORT_LABELS[s.sport] || s.sport || ""),
    minutes: s.duration_min ?? "",
  });
}

// After saving one of these kinds, a quiet line offers to let the AI coach fit the weeks
// around it (the maintainer's rule of 07-12-2026); saving itself never changes the plan.
// A race too (#424 part 2): saving it no longer rebuilds the plan; the AI coach revises the
// taper before it and the recovery after it (``weeks``, from the KB) when you ask.
export const ADJUST_KINDS = ["race", "camp", "tocht", "group_training", "unavailable"];
const ADJUST_DATES = 4; // the dates of a repeating event the request names

/** The ISO week number of a date (2027-01-05 → 1). */
export function isoWeek(iso) {
  const day = new Date(`${iso}T00:00:00Z`);
  const thursday = new Date(day);
  thursday.setUTCDate(day.getUTCDate() + 3 - ((day.getUTCDay() + 6) % 7));
  const first = new Date(Date.UTC(thursday.getUTCFullYear(), 0, 4));
  return 1 + Math.round(((thursday - first) / 86400000 - 3 + ((first.getUTCDay() + 6) % 7)) / 7);
}

// The dates an event covers, as words, and its first and last day: one date, a span, or
// the next dates of a repeating event.
function eventSpan(item) {
  if (item.kind === "race" && item.weeks?.first && item.weeks?.last) {
    return { first: item.weeks.first, last: item.weeks.last, words: shortDay(item.date) };
  }
  const occurrence = /@\d{4}-\d{2}-\d{2}$/.test(item.id || "");
  if (item.repeat && !occurrence && item.occurrences?.length) {
    const next = item.occurrences.filter((o) => o.date >= (item.next || o.date)).slice(0, ADJUST_DATES);
    const days = next.length ? next.map((o) => o.date) : [item.date];
    return { first: days[0], last: days[days.length - 1], words: days.map(shortDay).join(", ") };
  }
  const last = item.end_date && item.end_date > item.date ? item.end_date : item.date;
  const words = last === item.date ? shortDay(item.date) : `${shortDay(item.date)} – ${shortDay(last)}`;
  return { first: item.date, last, words };
}

function weeksOf(span) {
  const from = isoWeek(span.first);
  const to = isoWeek(span.last);
  return from === to ? String(from) : `${from}–${to}`;
}

/** The quiet line after saving: "Your plan for week 3–4 can absorb this better." */
export function adjustLine(item) {
  return t("Your plan for week {weeks} can absorb this better.", { weeks: weeksOf(eventSpan(item)) });
}

/** The request the AI coach gets, written out in the chat and not sent: the event, its
 * dates and the weeks, revised only there through a plan concept. */
export function adjustText(item, kindLabel) {
  const span = eventSpan(item);
  if (item.kind === "race") {
    return t("Race \"{name}\" on {date}, priority {priority}. Please revise only week {weeks} of my plan for it: the taper before it and the recovery after it, as the method gives them, through a plan concept with a preview.", {
      name: item.name,
      date: span.words,
      priority: item.priority || t("not set"),
      weeks: weeksOf(span),
    });
  }
  return t("{kind} \"{name}\" on {dates}. Please revise only week {weeks} of my plan for it, through a plan concept with a preview, and spread the load as evenly as possible within the method's rules.", {
    kind: kindLabel,
    name: item.name,
    dates: span.words,
    weeks: weeksOf(span),
  });
}
