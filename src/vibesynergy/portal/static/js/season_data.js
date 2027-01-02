// The numbers and words of the season chart (#1191), without any drawing: totals per week, the
// scale, the one sentence above it and what is not known. Data comes from the season-chart
// route, from a plan preview, or from any other source that hands over weeks in that shape
// (query/season_chart.py): this module and season_chart.js ask no server for anything.
//
// A week: { start, n, phase, kind, races, planned, done, sessions, was?, fitness? }; planned and
// done hold per sport { s, m, load, no_load, no_distance, estimate? } in seconds, metres and load. `was` is
// the same week in the plan as it is now, when a change makes it different.
import { distanceUnit, hoursMinutes, isNum, km, metresPerUnit, number, shortDate } from "./format.js";
import { N, t } from "./i18n.js";
import { sportLabel } from "./symbols.js";

export const METRICS = ["load", "hours", "distance"];
const FIELD = { load: "load", hours: "s", distance: "m" };
const MISSING = { load: "no_load", hours: "", distance: "no_distance" };
export const COACHING = "coaching";
/** Bottom to top in a bar, and left to right in the legend and the table. */
export const SPORT_ORDER = ["swim", "ride", "run", "walk", "strength", "core", "mobility", "other", COACHING];
export const WEEK_KINDS = { load: N("Load week"), recovery: N("Recovery week"), race: N("Race week"), taper: N("Taper week") };

/** What kind of week it is, in words. A load week the athlete is away for most of (a holiday)
 * is no load week. */
export function weekKind(week) {
  if (week?.away && week.kind === "load") return t("Week away");
  return Object.hasOwn(WEEK_KINDS, week?.kind || "") ? t(WEEK_KINDS[week.kind]) : "";
}

export const familyLabel = (family) => (family === COACHING ? t("Coaching") : sportLabel(family));
export const metricLabel = (metric) => ({ load: t("Load"), hours: t("Hours"), distance: distanceUnit() === "mi" ? t("Miles") : t("Kilometres") })[metric];

/** The value of one sport in a side (`week.planned`, `week.done`), or null when not known. */
export const valueOf = (side, family, metric) => {
  const v = side?.[family]?.[FIELD[metric]];
  return isNum(v) ? v : null;
};

/** A side's total: your own training; a training you gave is named beside it, never in it. */
export function total(side, metric) {
  const known = Object.keys(side || {}).filter((f) => f !== COACHING).map((f) => valueOf(side, f, metric)).filter(isNum);
  return known.length ? known.reduce((a, b) => a + b, 0) : null;
}

/** How many workouts (or week targets) of a side are not in its total. */
export const missing = (side, metric) => (MISSING[metric] ? Object.entries(side || {}).reduce((n, [f, row]) => n + (f === COACHING ? 0 : row[MISSING[metric]] || 0), 0) : 0);

/** Whether a load comes from the week's target, not from workouts: an estimate. */
export const isEstimate = (side, metric, family = "") => metric === "load" && Object.entries(side || {}).some(([f, row]) => row.estimate && (!family || f === family));

/** Whether there is something in a side of which nothing is known in this metric. */
export const allUnknown = (side, metric) => !isNum(total(side, metric)) && missing(side, metric) > 0;

/** An amount in words: "load 420", "8 h 30 min", "92 km". */
export function amount(metric, v) {
  if (!isNum(v)) return "–";
  if (metric === "load") return t("load {n}", { n: number(v) });
  return metric === "hours" ? hoursMinutes(v) : km(v, v / metresPerUnit() < 10 ? 1 : 0);
}

/** An amount in a table cell or on the axis: the bare number in the metric's own unit. */
export function figure(metric, v) {
  if (!isNum(v)) return "–";
  if (metric === "load") return number(v);
  return number(v / (metric === "hours" ? 3600 : metresPerUnit()), 1);
}

export const currentIndex = (data) => {
  const past = data.weeks.filter((w) => w.start <= data.today).length - 1;
  const last = data.weeks[past];
  return last && daysApart(last.start, data.today) < 7 ? past : -1;
};

export const daysApart = (from, to) => Math.round((Date.parse(`${to}T00:00:00Z`) - Date.parse(`${from}T00:00:00Z`)) / 86400000);

/** The week as it is now: `was` where the change makes it different, else the week itself. */
export const wasOf = (week) => week.was || week;

export const weekName = (week) => (week.n != null ? t("Week {n}", { n: week.n }) : t("Week of {date}", { date: shortDate(week.start) }));

/** The sports that have anything in these weeks, in drawing order. */
export function familiesIn(data) {
  const seen = new Set();
  for (const w of data.weeks) for (const side of [w.planned, w.done, w.was?.planned]) for (const f of Object.keys(side || {})) seen.add(f);
  return [...seen].sort((a, b) => (SPORT_ORDER.indexOf(a) + 1 || 99) - (SPORT_ORDER.indexOf(b) + 1 || 99));
}

export const anyKnown = (data, metric) => data.weeks.some((w) => [w.planned, w.done, w.was?.planned].some((side) => Object.keys(side || {}).some((f) => valueOf(side, f, metric))));

/** What the bars show first: the athlete's kept choice, else load; time when no load is known. */
export function firstMetric(data, kept) {
  if (METRICS.includes(kept) && anyKnown(data, kept)) return kept;
  return anyKnown(data, "load") ? "load" : "hours";
}

/** The top of the scale and its lines, in the metric's stored unit. */
export function scale(data, metric) {
  const unit = metric === "hours" ? 3600 : metric === "distance" ? metresPerUnit() : 1;
  let top = 0;
  for (const w of data.weeks) {
    const coached = valueOf(w.done, COACHING, metric) || 0;
    top = Math.max(top, total(w.planned, metric) || 0, (total(w.done, metric) || 0) + coached, total(w.was?.planned, metric) || 0);
  }
  if (!top) return { max: 1, ticks: [] };
  const raw = top / unit / 3;
  const size = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((s) => s * size).find((s) => s >= raw);
  const count = Math.ceil(top / unit / step - 1e-9);
  return { max: step * count * unit, ticks: Array.from({ length: count + 1 }, (_, i) => i * step * unit) };
}

// The race the season works to: the first A race still to come, else the last race.
function goalRace(data) {
  const all = data.weeks.flatMap((w) => w.races || []);
  return all.find((r) => r.priority === "A" && r.date >= data.today) || all.at(-1) || null;
}

const heaviest = (weeks, metric, side) => weeks.reduce((best, w) => ((total(side(w), metric) || 0) > (total(side(best), metric) || 0) ? w : best), weeks[0]);

const unknownText = (metric) => (metric === "distance" ? t("No distance is known for these weeks.") : t("No load is known for these weeks."));

/**
 * One sentence: what the chart shows. `view`: "season", "compare" (a changed plan next to the
 * plan as it is) or "near" (a few weeks around `index`).
 */
export function sentence(data, metric, { view = "season", index = -1 } = {}) {
  const { weeks } = data;
  const planned = weeks.filter((w) => Object.keys(w.planned).length);
  const done = weeks.filter((w) => Object.keys(w.done).length);
  if (!planned.length && !done.length && !weeks.some((w) => w.was)) return t("Nothing planned or done in these weeks.");
  if (!anyKnown(data, metric)) return unknownText(metric);
  // Without a plan to compare with, a preview is a new season and says what it holds.
  if (view === "compare" && data.has_plan) {
    const changed = weeks.filter((w) => w.was);
    if (!changed.length) return t("The weeks of your plan stay the same.");
    const top = (side) => amount(metric, total(side(heaviest(weeks, metric, side)), metric));
    return t("{n} of {total} weeks change; the heaviest week goes from {was} to {now}.", { n: changed.length, total: weeks.length, was: top((w) => wasOf(w).planned), now: top((w) => w.planned) });
  }
  if (view === "near" && weeks[index]) {
    const w = weeks[index];
    const plan = total(w.planned, metric);
    const past = w.start <= data.today;
    const parts = [
      !past ? "" : allUnknown(w.done, metric) ? t("done, but not known how much") : t("{amount} done", { amount: amount(metric, total(w.done, metric) ?? 0) }),
      isNum(plan) ? t("{amount} planned", { amount: amount(metric, plan) }) : Object.keys(w.planned).length ? t("planned, but not known how much") : past ? t("without a plan") : t("nothing planned"),
    ];
    return t("Week of {date}: {what}.", { date: shortDate(w.start), what: parts.filter(Boolean).join(", ") });
  }
  if (!planned.length) {
    const known = done.map((w) => total(w.done, metric)).filter(isNum);
    if (!known.length) return unknownText(metric);
    const mean = known.reduce((a, b) => a + b, 0) / known.length;
    return t("No plan in these weeks; in a week with training you did {mean} on average.", { mean: amount(metric, mean) });
  }
  const best = heaviest(planned, metric, (w) => w.planned);
  // From the first week to the last: a week off in between is a week of the plan too.
  const n = weeks.indexOf(planned.at(-1)) - weeks.indexOf(planned[0]) + 1;
  const vars = { n, top: amount(metric, total(best.planned, metric)), week: shortDate(best.start), from: shortDate(planned[0].start) };
  if (!isNum(total(best.planned, metric))) return metric === "distance" ? t("Your plan sets no distance in these weeks.") : t("Your plan has no known load in these weeks.");
  if (n === 1) return t("A plan of one week, from {from}, with {top} planned.", vars);
  const race = goalRace(data);
  // A plan without a race ends by itself, also with another race in it.
  const ends = weeks.find((w) => w.ends)?.ends;
  if (ends) return t("A plan of {n} weeks that ends on {date}; the heaviest week, from {week}, has {top} planned.", { ...vars, date: shortDate(ends) });
  return race
    ? t("A plan of {n} weeks with {race} on {date}; the heaviest week, from {week}, has {top} planned.", { ...vars, race: race.name, date: shortDate(race.date) })
    : t("A plan of {n} weeks from {from}; the heaviest week, from {week}, has {top} planned.", vars);
}

/** What the bars leave out because it is not known; "" when nothing is. */
export function missingText(data, metric) {
  let planned = 0;
  let done = 0;
  const sports = new Set();
  for (const w of data.weeks) {
    planned += missing(w.planned, metric);
    done += missing(w.done, metric);
    for (const side of [w.planned, w.done]) for (const [f, row] of Object.entries(side)) if (f !== COACHING && row[MISSING[metric]]) sports.add(familyLabel(f));
  }
  if (!planned && !done) return "";
  const vars = { planned, done, sports: [...sports].join(", ") };
  return metric === "distance"
    ? t("Without a known distance, so not in the bars: {planned} planned and {done} done ({sports}).", vars)
    : t("Without a known load, so not in the bars: {planned} planned and {done} done ({sports}).", vars);
}

/** Runs of weeks with the same phase: `{ from, length, phase }`. */
export function phaseRuns(weeks) {
  const runs = [];
  weeks.forEach((w, i) => {
    const last = runs.at(-1);
    if (last && last.phase === (w.phase || null)) last.length += 1;
    else runs.push({ from: i, length: 1, phase: w.phase || null });
  });
  return runs;
}

/** The days with a key or hard workout in a list of sessions. */
export const hardDays = (sessions) => new Set((sessions || []).filter((s) => s.planned && (s.key || s.hard)).map((s) => s.date)).size;

/** The longest workout, planned ones first; null when no duration is known. */
export function longest(sessions) {
  const by = (side) => (sessions || []).filter((s) => isNum(s[side]?.s)).sort((a, b) => b[side].s - a[side].s)[0];
  const planned = by("planned");
  if (planned) return { ...planned, seconds: planned.planned.s };
  const done = by("done");
  return done ? { ...done, seconds: done.done.s } : null;
}
