// One week view (#424 phase c): Plan → Calendar · Week, and the "This week" tile on Today,
// which is the same view in compact form. In order: the week's text from the plan (a closed
// bar), the conclusion in one sentence, plan against done per sport (a bar with a fill for
// done and a tick for where the plan says you should be now; behind is hatched, has a
// triangle and bold numbers), the watch check and a group training waiting for you (only
// when there is something), then the days: today open, the others closed. In compact form
// the days before today fold into one line. A tap on a sport row filters the days to that
// sport. Every item shows its sport, kind (colour bar and icon), origin and status as icons
// with a name (calendar_icons.js); a tap on any item opens its sheet (calendar_item.js), a
// workout of the plan too (#424 phase d2); a done one opens its activity.
import { summarySpan, workoutLine } from "./accordion.js";
import { get } from "./api.js";
import { addDays, clockOfMinutes, clockOfText, esc, hoursMinutes, isNum, km as kmText, localMinutes, longDate, mondayOf, number, parseClock, weekday } from "./format.js";
import { N, t } from "./i18n.js";
import { sportIcon, sportKey, sportLabel } from "./symbols.js";
import { sportIconHtml } from "./calendar_sport.js";
import { STATUS_LABELS, calIcon, iconLegendHtml, keyIcon, kindIcon, originIcon, statusIcon, twiceIcon } from "./calendar_icons.js";
import { watchRowHtml } from "./garmin_watch.js";
import { richSummary, richTextHtml } from "./rich_text.js";
import { plainName } from "./workout_read.js";
import { workoutHtml } from "./workout_text.js";
import { PLAN_PREFIX } from "./calendar_item.js";
import { once, phaseText } from "./plan_phase.js";
import { weekKind } from "./season_data.js";
import { planBarsHtml, sportsWithPlan } from "./plan_bars.js";
import { bindWeekTalk, weekTalkButtonHtml } from "./week_chat.js";
import { choose, doneText, fitRequest, hoursLineHtml, undo } from "./plan_hours_line.js";

const hours = (seconds) => number((seconds || 0) / 3600, 1);
const hoursText = (seconds) => t("{n} h", { n: hours(seconds) });

/** Everything the view needs for the week of `day`: the calendar's days, plan against done,
 * and the plan's week (number, phase, kind) with the watch check. */
export async function loadWeek(day) {
  const start = mondayOf(day);
  const [calendar, progress, planning] = await Promise.all([
    // From the day before: an item past midnight has its remainder on the Monday.
    get("schedule", { start: addDays(start, -1), end: addDays(start, 6) }),
    get("schedule/progress", { week: start }).then((r) => r.data, () => null),
    get("planning", { week: start, week_only: true }).then((r) => r.data, () => null),
  ]);
  return { start, data: calendar.data, timezone: calendar.meta?.timezone, progress, planning };
}

/** The statuses of a training that was not done, or not on this day. */
export const LEFT = new Set(["missed", "skipped", "moved"]);

/** A week of the plan in words: "Week 9", and "Base · Load week"; `hours` its planned hours,
 * "~6 h". */
export function planWeekWords(planWeek) {
  return {
    name: isNum(planWeek?.number) ? t("Week {n}", { n: number(planWeek.number) }) : "",
    meta: once([phaseText(planWeek?.phase), weekKind(planWeek)]).join(" · "),
    hours: isNum(planWeek?.hours) ? `~${t("{n} h", { n: number(planWeek.hours, 1) })}` : planWeek?.hours_label || "",
  };
}

// The week's text from the plan (it was the Week tab), as one closed bar: on top of the week
// view, and at the start of every week in the month's Overview. The summary says it in a few
// words: the week's number, phase and kind, and the hours planned. Every bar is in one group
// (`name`), so one is open at a time. Nothing when the plan says nothing about the week,
// unless `always` (the month's Overview).
export function weekBarHtml(start, data, planWeek, { always = false, below = "", done = "", open = false } = {}) {
  const week = data.weeks.find((w) => w.start === start);
  const note = (week?.note || "").trim();
  const focus = note ? richSummary(note) : "";
  const targets = (week?.targets || []).filter((x) => isNum(x.time_s) && x.time_s > 0);
  if (!always && !week?.title && !note && !targets.length && !planWeek) return "";
  const { name, meta } = planWeekWords(planWeek);
  const title = (planWeek ? name : week?.title) || t("Week of {date}", { date: longDate(start) });
  const planned = Object.values(data.week_planned?.[start] || {});
  // The total comes from the query layer (`week_goal_s`), the same rule as the Σ row of
  // "plan against done": the week targets without optional sessions, else the required ones.
  const time = data.week_goal_s?.[start] || 0;
  const distance = planned.reduce((sum, p) => sum + (isNum(p.distance_m) ? p.distance_m : 0), 0);
  const amount = [time ? hoursMinutes(time) : planWeek?.hours_label || "", distance > 0 ? kmText(distance) : ""].filter(Boolean).join(" · ");
  const lead = meta || (focus ? workoutLine(focus) : "");
  // With the week's progress (the calendar's week view) the summary says the hours done
  // against the plan; otherwise the hours planned.
  const line = [lead, done || (amount ? t("{amount} planned", { amount }) : "")].filter(Boolean).join(" · ");
  return `<details class="collapsible card sched-week-text" name="sched-week" data-week-text data-week="${esc(start)}"${always ? "" : ' data-open-key="week-text"'}${open ? " open" : ""}>
    <summary><h2>${esc(title)}</h2> ${summarySpan(line || t("Nothing planned yet"))}</summary>
    ${meta ? `<p class="sub">${esc(meta)}</p>` : ""}
    ${note ? `<div class="wp-focus" data-week-note>${richTextHtml(note)}</div>` : ""}
    ${targets.length ? `<p class="sub">${esc(t("Targets this week"))}</p><ul class="plain sched-sports">${targets.map((x) => `<li data-sport="${esc(sportKey(x.family))}"><span class="sport-icon">${sportIcon(sportKey(x.family))}</span>${esc(sportLabel(x.family))} ${esc(hoursMinutes(x.time_s))}</li>`).join("")}</ul>` : ""}
    ${meta || note || targets.length || below ? "" : `<p class="sub">${esc(t("The plan says nothing about this week yet."))}</p>`}
    ${below}
  </details>`;
}

// Plan against done ------------------------------------------------------------------------


/** The conclusion first, in two parts: the status in a few words, then the figures. */
export function conclusionParts(progress) {
  const sports = sportsWithPlan(progress);
  if (!progress?.has_plan || !sports.length) return { headline: "", detail: "" };
  const totals = progress.totals || {};
  const behind = sports.filter((s) => s.state === "behind");
  const done = hoursText(totals.done_s);
  // A week that is over: what became of it, against the whole week's plan.
  if (progress.end && progress.today && progress.end < progress.today) {
    const planned = hoursText(totals.goal_s);
    if (!totals.done_s) return { headline: t("None of the {planned} planned was done.", { planned }), detail: "" };
    const short = behind.map((s) => t("{sport} {time}", { sport: sportLabel(s.family), time: hoursMinutes(s.behind_s) })).join(", ");
    return { headline: t("{done} done, {planned} planned.", { done, planned }), detail: short ? t("Less than planned: {list}.", { list: short }) : "" };
  }
  const lag = behind.map((s) => t("{sport} is {time} behind", { sport: sportLabel(s.family), time: hoursMinutes(s.behind_s) })).join(", ");
  if (!totals.expected_s) {
    return { headline: t("The week starts: {planned} planned.", { planned: hoursText(totals.goal_s) }), detail: "" };
  }
  const expected = hoursText(totals.expected_s);
  // More done than planned until now (as the figures read): "of the" would not add up.
  const more = totals.done_s > totals.expected_s && done !== expected;
  const so_far = more ? t("{done} done, {expected} planned so far.", { done, expected }) : t("You did {done} of the {expected} planned so far.", { done, expected });
  if (totals.state === "behind") return { headline: t("Behind schedule."), detail: `${so_far}${lag ? ` ${t("{list}.", { list: lag })}` : ""}` };
  if (behind.length) return { headline: t("Almost on schedule."), detail: `${so_far} ${t("Only {list}.", { list: lag })}` };
  return { headline: more ? t("Ahead of schedule.") : t("On schedule."), detail: so_far };
}

/** The conclusion first, in one or two short sentences (advice first, numbers as meaning). */
export function conclusionText(progress) {
  const { headline, detail } = conclusionParts(progress);
  return [headline, detail].filter(Boolean).join(" ");
}

// What needs attention --------------------------------------------------------------------

// A group training you join (RunSynergy role athlete) that is still to come this week. As
// the trainer you give it, so nothing waits for you. VibeSynergy's link to RunSynergy reads
// only; passing your attendance there is not possible from here yet.
function groupWaiting(data, today) {
  return (data.events || []).filter((e) => e.runsynergy && e.rs_role === "athlete" && e.kind === "group_training" && e.date >= today);
}

function groupRowHtml(events, canEdit) {
  if (!events.length) return "";
  const rows = events.map((e) => {
    const when = [weekday(e.date), Number(e.date.slice(8)), clockOfText(e.start_time)].filter(Boolean).join(" ");
    const name = `${e.title} · ${when}`;
    const open = canEdit && e.id
      ? `<button type="button" class="linkish" data-item-open="${esc(e.id)}" aria-label="${esc(t("Open {name}", { name: e.title }))}">${esc(name)}</button>`
      : esc(name);
    return `<li>${kindIcon("group_training")} ${open} <span class="sub">${esc(t("Coming? Let RunSynergy know."))}</span></li>`;
  }).join("");
  return `<ul class="plain wv-attn wv-group" data-wv-group>${rows}</ul>`;
}

// The days ---------------------------------------------------------------------------------

function eventsOn(date, data) {
  return (data.events || []).filter((e) => e.date <= date && date < (e.end || addDays(e.date, 1)));
}

/** The id that opens planned session `p` in the item sheet (#424 phase d2): the item that
 * carries it as its workout, else the plan item `plan:<session id>`; none when the plan is
 * not VibeSynergy's own or the session was done (its activity opens then). */
export function planItemId(p, data, carriers = new Map()) {
  if (!data.editable || !p.session_id || p.status === "done" || p.status === "changed") return "";
  return carriers.get(p.session_id)?.id || `${PLAN_PREFIX}${p.session_id}`;
}

/** The items of a day that carry a planned session as their workout, by session id. */
export function carriersOn(events) {
  return new Map(events.filter((e) => e.workout_id).map((e) => [e.workout_id, e]));
}

/** Whether a planned session was done: then the activity stands for it, and for the item that
 * carries it. */
export const isDone = (p) => Boolean((p.done || []).length) || p.status === "done" || p.status === "changed";

/** The items of a day without those whose planned session was done: these show as done. */
export function openEvents(day, events) {
  const done = new Set(day.planned.filter(isDone).map((p) => p.session_id));
  return events.filter((e) => !e.workout_id || !done.has(e.workout_id));
}

/** What became of an item's training: missed on a day that is past, skipped or moved away. */
function trainingStatus(event, workout, today) {
  if (event.away) return event.away.state;
  return workout?.status === "missed" && event.date < today ? "missed" : "";
}

/** Whether nothing of a day that is past was left undone: a moment without a workout of the
 * plan asks nothing. */
const allDone = (items) => items.length > 0 && items.every((i) => i.status === "done" || (!i.plan && !LEFT.has(i.status)));

/** Every item of a day, in one shape: kind, sport, title, time, origin, status. A planned
 * session an item of the day carries is that item, once (#424 phase d2): the item while it is
 * to do, the activity once it was done. */
export function dayItems(day, data, { today, missing = new Set() }) {
  const out = [];
  for (const r of data.races.filter((x) => x.date === day.date)) {
    out.push({ kind: "race", sport: r.sport, title: r.title || t("Race"), id: r.id, origin: "own" });
  }
  const events = eventsOn(day.date, data);
  const carriers = carriersOn(events);
  const planOf = new Map(day.planned.filter((p) => carriers.has(p.session_id) && !isDone(p)).map((p) => [p.session_id, p]));
  for (const e of openEvents(day, events)) {
    const waiting = e.runsynergy && e.rs_role === "athlete" && e.kind === "group_training" && e.date >= today;
    const workout = planOf.get(e.workout_id);
    // A class the item has no sport of its own for (Pilates) has that of its session.
    const sport = workout && (!e.sport || e.sport === "other") ? sportKey(workout.sport) : e.sport;
    out.push({ kind: e.kind || "other", sport, title: e.title, time: e.start_time, minutes: e.duration_min, seconds: workout?.planned_s, key: workout?.key, id: e.id, origin: e.origin || (e.runsynergy ? "runsynergy" : "own"), status: trainingStatus(e, workout, today) || (waiting ? "waiting" : missing.has(e.workout_id) ? "no_watch" : "") });
  }
  for (const p of day.planned) {
    if (planOf.has(p.session_id)) continue;
    const did = (p.done || [])[0];
    const done = p.status === "done" || p.status === "changed";
    const carrier = carriers.get(p.session_id);
    out.push({
      id: planItemId(p, data, carriers),
      kind: carrier?.kind || "workout",
      sport: sportKey(p.sport),
      plan: true,
      key: p.key,
      title: carrier?.title || p.title || did?.name || sportLabel(p.sport),
      seconds: did?.moving_s ?? p.planned_s,
      startUtc: did?.start_utc,
      origin: "plan",
      status: done ? "done" : p.status === "missed" ? "missed" : missing.has(p.session_id) ? "no_watch" : "",
      session: p,
      activity: did?.id,
      twice: did?.recorded_twice,
      date: day.date,
    });
  }
  for (const d of day.done) {
    out.push({ kind: "workout", sport: sportKey(d.sport), plan: true, title: d.name || sportLabel(d.sport), seconds: d.moving_s, startUtc: d.start_utc, origin: "own", status: "done", activity: d.id, twice: d.recorded_twice });
  }
  return out;
}

const DAY_MINUTES = 24 * 60;

/** Where an item starts and ends, in minutes after midnight of the day it starts on; an end
 * past midnight is over 1440. Null without a start: an all-day item. */
export function spanOf(item, timezone) {
  const start = item.time ? parseClock(item.time) : item.startUtc ? localMinutes(item.startUtc, timezone) : null;
  if (start === null || start === undefined) return null;
  const length = isNum(item.minutes) && item.minutes > 0 ? item.minutes : isNum(item.seconds) && item.seconds > 0 ? Math.round(item.seconds / 60) : 60;
  return { start, end: start + length };
}

/** "23:30–00:30": a span as the region writes its clock times. */
export function spanText(span) {
  return `${clockOfMinutes(span.start)}–${clockOfMinutes(span.end)}`;
}

/** The items of `date` as the week and the Day view show them, each with its `span`. An item
 * past midnight shows its real end, and comes back on the next day as its remainder
 * (`carried`). The remainder has no length: the hours count on the day it starts. */
export function shownItems(date, data, { today, missing, timezone }) {
  const itemsOf = (day) => {
    const entry = data.days.find((d) => d.date === day);
    return entry ? dayItems(entry, data, { today, missing }).map((item) => ({ ...item, span: spanOf(item, timezone) })) : [];
  };
  const past = (item) => (item.span?.end ?? 0) > DAY_MINUTES;
  const own = itemsOf(date).map((item) => (past(item) ? { ...item, when: spanText(item.span) } : item));
  const carried = itemsOf(addDays(date, -1))
    // An item of several days stands on this day itself.
    .filter((item) => past(item) && !(item.id && own.some((o) => o.id === item.id)))
    .map((item) => {
      const span = { start: 0, end: Math.min(DAY_MINUTES, item.span.end - DAY_MINUTES) };
      return { ...item, span, when: spanText(span), seconds: null, minutes: null, carried: true };
    });
  return [...carried, ...own];
}

/** One item as a row: its sport, title, time and icons; a tap opens it. `style` places it (the
 * Day view's time line, #466). */
export function itemHtml(item, { canEdit, data, style = "" }) {
  const sport = item.plan ? `<span class="sport-icon" role="img" aria-label="${esc(sportLabel(item.sport))}" title="${esc(sportLabel(item.sport))}">${sportIcon(item.sport)}</span>` : sportIconHtml(item.sport) || `<span aria-hidden="true"></span>`;
  const meta = [item.when ?? clockOfText(item.time), isNum(item.seconds) && item.seconds > 0 ? hoursMinutes(item.seconds) : "", LEFT.has(item.status) ? t(STATUS_LABELS[item.status]) : ""].filter(Boolean).join(" · ");
  const icons = `<span class="wv-icons">${item.kind === "workout" ? "" : kindIcon(item.kind)}${keyIcon(item.key)}${originIcon(item.origin)}${twiceIcon(item.twice)}${statusIcon(item.status)}</span>`;
  const text = `<span class="wv-title">${esc(plainName(item.title))}${meta ? `<span class="sub wv-meta">${esc(meta)}</span>` : ""}</span>`;
  const head = `<span class="wv-bar" data-kind="${esc(item.kind)}" aria-hidden="true"></span>${sport}${text}${icons}`;
  const attrs = `class="wv-item" data-kind="${esc(item.kind)}" data-sport="${esc(sportKey(item.sport || "other"))}"${item.status ? ` data-status="${esc(item.status)}"` : ""}${style ? ` style="${esc(style)}"` : ""}`;
  if (item.id && canEdit) {
    return `<li ${attrs}><button type="button" class="wv-open" data-item-open="${esc(item.id)}" aria-label="${esc(t("Open {name}", { name: plainName(item.title) }))}">${head}</button></li>`;
  }
  if (item.activity) {
    return `<li ${attrs}><a class="wv-open" href="#/activity/${encodeURIComponent(item.activity)}">${head}</a></li>`;
  }
  // A workout that does not open the sheet (a shared view, or a plan VibeSynergy does not
  // lead) still folds open on its text.
  const p = item.session;
  if (p?.description) {
    return `<li ${attrs}><details class="wv-workout" name="wv-item"><summary class="wv-open">${head}</summary>
      ${workoutHtml(p.description, item.sport)}</details></li>`;
  }
  return `<li ${attrs}><span class="wv-open">${head}</span></li>`;
}

/** The address of the Day view of `date` in the calendar (#466). */
export const dayViewHref = (date) => `#/schedule?view=day&date=${date}`;

/** "Day ›": the Day view of `date` in the calendar (#466). */
export function dayLinkHtml(date) {
  return `<a href="${esc(dayViewHref(date))}" aria-label="${esc(t("Day view, {date}", { date: longDate(date) }))}">${esc(t("Day"))} <span aria-hidden="true">›</span></a>`;
}

function sumSeconds(items) {
  return items.reduce((sum, i) => sum + (isNum(i.seconds) && !i.twice ? i.seconds : 0), 0);
}

function iconRow(items) {
  const seen = [...new Set(items.map((i) => i.sport).filter(Boolean))];
  return `<span class="wv-day-icons" aria-hidden="true">${seen.map((s) => `<span class="sport-icon">${sportIcon(sportKey(s))}</span>`).join("")}</span>`;
}

function dayHtml(day, items, ctx) {
  const { today, group, open, canEdit, data, dayLinks } = ctx;
  const isToday = day.date === today;
  const seconds = sumSeconds(items);
  const ticked = day.date < today && allDone(items);
  const head = `<span class="wv-day-name">${esc(weekday(day.date))} ${esc(String(Number(day.date.slice(8))))}</span>${isToday ? ` <span class="chip planned">${esc(t("Today"))}</span>` : ""}
    ${iconRow(items)}<span class="sub wv-day-hours">${esc(seconds ? hoursText(seconds) : items.length ? items[0].title : t("Rest"))}${ticked ? statusIcon("done") : items.some((i) => i.status === "missed") ? statusIcon("missed") : ""}</span>`;
  const body = items.length
    ? `<ul class="plain wv-items">${items.map((i) => itemHtml(i, { canEdit, data })).join("")}</ul>`
    : `<p class="sub">${esc(ctx.filter ? t("Nothing in this sport") : t("Rest"))}</p>`;
  // Every day leads to its Day view (#466).
  const link = dayLinks ? `<p class="wv-day-link">${dayLinkHtml(day.date)}</p>` : "";
  // In the calendar's Overview a day is not folded: the week is a list you read at a glance.
  if (ctx.flat) {
    return `<li class="wv-day is-flat${isToday ? " is-today" : ""}${day.date < today ? " is-past" : ""}" data-day="${day.date}"${isToday ? ' aria-current="date"' : ""}>
    <h2 class="wv-day-head" aria-label="${esc(longDate(day.date))}">${head}</h2>${body}${link}</li>`;
  }
  return `<li class="wv-day${isToday ? " is-today" : ""}${day.date < today ? " is-past" : ""}" data-day="${day.date}"${isToday ? ' aria-current="date"' : ""}>
    <details name="${esc(group)}"${open ? " open" : ""}><summary aria-label="${esc(longDate(day.date))}">${head}</summary>${body}${link}</details></li>`;
}

function pastLineHtml(days, perDay, ctx) {
  const items = days.flatMap((d) => perDay.get(d.date));
  const first = weekday(days[0].date);
  const last = weekday(days.at(-1).date);
  const span = days.length > 1 ? `${first}–${last}` : first;
  const ok = allDone(items);
  const rows = days.map((d) => {
    const mine = perDay.get(d.date);
    if (!mine.length) return "";
    return `<li class="wv-past-day"><span class="sub">${esc(weekday(d.date))} ${esc(String(Number(d.date.slice(8))))}</span><ul class="plain wv-items">${mine.map((i) => itemHtml(i, ctx)).join("")}</ul></li>`;
  }).join("");
  return `<li class="wv-day is-past" data-day="${days[0].date}"><details name="${esc(ctx.group)}"><summary aria-label="${esc(t("{from} to {to}", { from: longDate(days[0].date), to: longDate(days.at(-1).date) }))}">
    <span class="wv-day-name">${esc(span)}</span>${iconRow(items)}<span class="sub wv-day-hours">${esc(hoursText(sumSeconds(items.filter((i) => i.status === "done"))))}${ok ? statusIcon("done") : ""}</span></summary>
    ${rows ? `<ul class="plain">${rows}</ul>` : `<p class="sub">${esc(t("Rest"))}</p>`}</details></li>`;
}

/**
 * The whole week view. `compact`: the tile on Today (the days before today in one line);
 * `list`: Overview (every coming day open); `wide`: the full calendar on a wide screen (seven
 * columns, every day open). `uid`: its own group of folds, for a week shown next to another
 * (the chat over the calendar).
 */
export function weekViewHtml(week, { today, anchor = today, compact = false, list = false, wide = false, phone = false, moreOpen = false, canEdit = false, filter = "", dayLinks = true, talk = null, hoursNotice = null, uid = "" }) {
  const { start, data, timezone, progress, planning } = week;
  const planWeek = (planning?.plan?.weeks || []).find((w) => w.start === start);
  const thisWeek = start <= today && today <= addDays(start, 6);
  const missing = new Set((planning?.horizon?.missing || []).map((m) => m.session_id));
  const { headline, detail } = conclusionParts(progress);
  const watch = thisWeek && canEdit ? watchRowHtml(planning?.horizon) : "";
  const group = thisWeek ? groupRowHtml(groupWaiting(data, today), canEdit) : "";
  const perDay = new Map(data.days.map((d) => [d.date, shownItems(d.date, data, { today, missing, timezone }).filter((i) => !filter || sportKey(i.sport || "other") === filter)]));
  const allOpen = list || wide;
  // The calendar's Overview (not the grid, not the tile on Today): every day open as a block,
  // none folded, so the whole period reads without a tap.
  const ctx = { today, canEdit, data, filter, dayLinks, flat: list && !compact };
  const days = data.days.filter((d) => d.date >= start && d.date <= addDays(start, 6));
  const past = compact && thisWeek ? days.filter((d) => d.date < today) : [];
  const rows = [
    past.length ? pastLineHtml(past, perDay, { ...ctx, group: `${uid}wv-day` }) : "",
    ...days.filter((d) => !past.includes(d)).map((d) => dayHtml(d, perDay.get(d.date), {
      ...ctx,
      // One open at a time, today first; in Overview and on a wide screen each day is its
      // own group, so every day can be open.
      group: allOpen ? `${uid}wv-day-${d.date}` : `${uid}wv-day`,
      // The grid opens the day in the address (today by default), else today.
      open: allOpen ? !(list && d.date < today) || wide : d.date === (anchor >= start && anchor <= addDays(start, 6) ? anchor : thisWeek ? today : anchor),
    })),
  ].join("");
  const chip = filter
    ? `<p class="wv-filter"><button type="button" class="btn small" data-wv-filter="" aria-label="${esc(t("Show every sport"))}">${esc(t("Filter: {sport}", { sport: sportLabel(filter) }))} <span aria-hidden="true">✕</span></button></p>`
    : "";
  const talkHtml = talk && !compact ? weekTalkButtonHtml(start, today, talk) : "";
  const bars = planBarsHtml(progress, { filter });
  const legend = compact ? "" : iconLegendHtml();
  // On a phone the days come first (#463): the status in one line, what needs you, then the
  // days. In the calendar (not the compact tile on Today) plan against done is one closed row
  // at the top on every width, above the days; all weeks are Plan → Progress.
  const stacked = phone && !compact && !wide;
  const below = !compact;
  const sentence = headline ? `<p class="wv-conclusion"><span class="wv-headline">${esc(headline)}</span>${detail ? ` <span class="wv-detail">${esc(detail)}</span>` : ""}</p>` : detail ? `<p class="wv-conclusion">${esc(detail)}</p>` : "";
  const total = progress?.totals;
  const done = total && isNum(total.goal_s) && total.goal_s > 0 ? t("{done} / {total} {unit}", { done: hours(total.done_s), total: hours(total.goal_s), unit: t("h") }) : "";
  // In the calendar the week's note holds plan against done: the conclusion, the bars and the
  // way to every week, in the same closed row as the note (#617). The tile on Today keeps its
  // sentence and bars on top.
  const inNote = below && (bars || sentence) ? `${sentence}${bars}${legend}${canEdit ? progressLinkHtml() : ""}` : "";
  const weekBar = weekBarHtml(start, data, planWeek, { always: Boolean(inNote), below: inNote, done: inNote ? done : "", open: moreOpen });
  // One quiet line under the week header when the hours target is not what the week can hold
  // (#679 P04); the athlete's own calendar only, not the compact tile and not a shared view.
  const hoursLine = below && canEdit
    ? hoursLineHtml(planWeek?.hours_detail, {
      freeDay: days.some((d) => d.date >= today && !dayItems(d, data, { today }).length),
      coach: Boolean(talk?.coach_chat),
      notice: hoursNotice,
    })
    : "";
  const top = below
    ? `${weekBar}${hoursLine}${talkHtml}${watch}${group}`
    : `${weekBar}${sentence}${talkHtml}${bars}${watch}${group}`;
  return `<div class="week-view${compact ? " is-compact" : ""}${wide ? " is-wide" : ""}${stacked ? " is-stacked" : ""}" data-week-view>
    <div class="wv-summary">
      ${top}
    </div>
    ${chip}
    <ol class="plain wv-days" aria-label="${esc(t("Days of the week"))}">${rows}</ol>
  </div>`;
}

/** The way to every week's plan against done: Plan → Progress. */
export function progressLinkHtml() {
  return `<p class="sub wv-progress-link"><a href="#/planning/progress">${esc(t("Every week in Plan → Progress"))}</a></p>`;
}

/** Draw the week into `host` and redraw it when a sport row filters it. */
/** `kept`: what the athlete has standing in the week (the filter, the notice of the hours
 * line with its Undo); a host that draws the week again passes the same on. */
export function bindWeekView(host, week, options, { onDraw = () => {}, onChange = () => {}, kept = {} } = {}) {
  let filter = kept.filter ?? (options.filter || "");
  const hoursDetail = () => (week.planning?.plan?.weeks || []).find((w) => w.start === week.start)?.hours_detail;
  // A gap that is back (undone elsewhere) says more than the notice of a change before it.
  let hoursNotice = hoursDetail()?.reason ? null : kept.hoursNotice || null;
  if (options.talk) bindWeekTalk(host);
  const draw = () => {
    const moreOpen = Boolean(host.querySelector("[data-week-text]")?.open);
    Object.assign(kept, { filter, hoursNotice });
    host.innerHTML = weekViewHtml(week, { ...options, filter, moreOpen, hoursNotice });
    onDraw(host);
  };
  // The hours line's choices (#679 P04): the week's data is read again after a change.
  const reload = async (focus) => {
    Object.assign(week, await loadWeek(week.start));
    draw();
    (host.querySelector(focus) || host.querySelector("details[data-week-text] > summary"))?.focus();
  };
  host.addEventListener("click", async (event) => {
    const off = event.target.closest("[data-hours-off]");
    if (off && host.contains(off)) return; // greyed: its reason is next to it
    const pick = event.target.closest("[data-hours-choice]");
    const back = event.target.closest("[data-hours-undo]");
    if (!host.contains(pick || back)) return;
    const detail = hoursDetail();
    if (back) {
      await undo(back.dataset.hoursUndo);
      hoursNotice = null;
      await reload("[data-hours-line] button");
      onChange();
      return;
    }
    const choice = pick.dataset.hoursChoice;
    if (choice.startsWith("fit-")) {
      const { askChat } = await import("./chat.js");
      await askChat(pick, { text: fitRequest(choice, week.start, detail) });
      return;
    }
    const done = (await choose(week.start, choice)).data;
    hoursNotice = choice === "target" ? { text: doneText(detail, done.target_min), revision: done.revision } : null;
    await reload("[data-hours-line] button");
    onChange();
  });
  host.addEventListener("click", (event) => {
    const button = event.target.closest("[data-wv-filter]");
    if (!button || !host.contains(button)) return;
    const next = button.dataset.wvFilter;
    filter = next && next !== filter ? next : "";
    draw();
    host.querySelector(filter ? `[data-wv-filter="${filter}"]` : ".wv-sports button")?.focus();
  });
  draw();
}
