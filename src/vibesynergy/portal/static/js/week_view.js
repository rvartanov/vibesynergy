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
import { addDays, esc, hoursMinutes, isNum, km as kmText, longDate, number, weekday } from "./format.js";
import { N, t } from "./i18n.js";
import { sportIcon, sportKey, sportLabel } from "./symbols.js";
import { sportIconHtml } from "./calendar_sport.js";
import { calIcon, iconLegendHtml, kindIcon, originIcon, statusIcon } from "./calendar_icons.js";
import { watchRowHtml } from "./garmin_watch.js";
import { workoutHtml } from "./workout_text.js";
import { PLAN_PREFIX } from "./calendar_item.js";

const WEEK_KINDS = { load: N("Load week"), recovery: N("Recovery week"), race: N("Race week"), taper: N("Taper week") };
const SPORT_STATE = { ahead: N("ahead of schedule"), on_track: N("on schedule"), behind: N("behind schedule") };

/** Monday of the training week of `day` (the plan's weeks run Monday to Sunday). */
export function mondayOf(day) {
  return addDays(day, -((new Date(`${day}T00:00:00Z`).getUTCDay() + 6) % 7));
}

const hours = (seconds) => number((seconds || 0) / 3600, 1);
const hoursText = (seconds) => t("{n} h", { n: hours(seconds) });

/** Everything the view needs for the week of `day`: the calendar's days, plan against done,
 * and the plan's week (number, phase, kind) with the watch check. */
export async function loadWeek(day) {
  const start = mondayOf(day);
  const [calendar, progress, planning] = await Promise.all([
    get("schedule", { start, end: addDays(start, 6) }),
    get("schedule/progress", { week: start }).then((r) => r.data, () => null),
    get("planning", { week: start }).then((r) => r.data, () => null),
  ]);
  return { start, data: calendar.data, progress, planning };
}

// The week's text from the plan (it was the Week tab), as one closed bar: on top of the week
// view, and at the start of every week in the month's Overview. The summary says it in a few
// words: the week's number, phase and kind, and the hours planned. Every bar is in one group
// (`name`), so one is open at a time. Nothing when the plan says nothing about the week,
// unless `always` (the month's Overview).
export function weekBarHtml(start, data, planWeek, { always = false } = {}) {
  const week = data.weeks.find((w) => w.start === start);
  const note = (week?.note || "").trim();
  const [focus, ...more] = note ? note.split(/\n\s*\n/) : [];
  const targets = (week?.targets || []).filter((x) => isNum(x.time_s) && x.time_s > 0);
  if (!always && !week?.title && !note && !targets.length && !planWeek) return "";
  const name = isNum(planWeek?.number) ? t("Week {n}", { n: number(planWeek.number) }) : "";
  const title = (planWeek ? name : week?.title) || t("Week of {date}", { date: longDate(start) });
  const meta = [planWeek?.phase, planWeek?.kind && WEEK_KINDS[planWeek.kind] ? t(WEEK_KINDS[planWeek.kind]) : ""].filter(Boolean).join(" · ");
  const planned = Object.values(data.week_planned?.[start] || {});
  // The total comes from the query layer (`week_goal_s`), the same rule as the Σ row of
  // "plan against done": the week targets without optional sessions, else the required ones.
  const time = data.week_goal_s?.[start] || 0;
  const distance = planned.reduce((sum, p) => sum + (isNum(p.distance_m) ? p.distance_m : 0), 0);
  const amount = [time ? hoursMinutes(time) : planWeek?.hours_label || "", distance > 0 ? kmText(distance) : ""].filter(Boolean).join(" · ");
  const lead = meta || (focus ? workoutLine(focus) : "");
  const line = [lead, amount ? t("{amount} planned", { amount }) : ""].filter(Boolean).join(" · ");
  const rest = more.join("\n\n").trim();
  return `<details class="collapsible card sched-week-text" name="sched-week" data-week-text data-week="${esc(start)}">
    <summary><h2>${esc(title)}</h2> ${summarySpan(line || t("Nothing planned yet"))}</summary>
    ${meta ? `<p class="sub">${esc(meta)}</p>` : ""}
    ${focus ? `<p class="wp-focus">${esc(t("Focus: {text}", { text: focus.trim() }))}</p>` : ""}
    ${targets.length ? `<p class="sub">${esc(t("Targets this week"))}</p><ul class="plain sched-sports">${targets.map((x) => `<li data-sport="${esc(sportKey(x.family))}"><span class="sport-icon">${sportIcon(sportKey(x.family))}</span>${esc(sportLabel(x.family))} ${esc(hoursMinutes(x.time_s))}</li>`).join("")}</ul>` : ""}
    ${rest ? `<div class="plan-note">${esc(rest).replaceAll("\n", "<br>")}</div>` : ""}
    ${meta || focus || targets.length || rest ? "" : `<p class="sub">${esc(t("The plan says nothing about this week yet."))}</p>`}
  </details>`;
}

// Plan against done ------------------------------------------------------------------------

const sportsWithPlan = (progress) => (progress?.sports || []).filter((s) => (s.goal_s || 0) > 0);

/** The conclusion first, in one or two short sentences (advice first, numbers as meaning). */
export function conclusionText(progress) {
  const sports = sportsWithPlan(progress);
  if (!progress?.has_plan || !sports.length) return "";
  const totals = progress.totals || {};
  const behind = sports.filter((s) => s.state === "behind");
  const lag = behind.map((s) => t("{sport} is {time} behind", { sport: sportLabel(s.family), time: hoursMinutes(s.behind_s) })).join(", ");
  if (!totals.expected_s) {
    return t("The week starts: {planned} planned.", { planned: hoursText(totals.goal_s) });
  }
  const so_far = t("You did {done} of the {expected} planned so far.", { done: hoursText(totals.done_s), expected: hoursText(totals.expected_s) });
  if (totals.state === "behind") return `${t("Behind schedule.")} ${so_far}${lag ? ` ${t("{list}.", { list: lag })}` : ""}`;
  if (behind.length) return `${t("Almost on schedule.")} ${so_far} ${t("Only {list}.", { list: lag })}`;
  return `${t("On schedule.")} ${so_far}`;
}

function sportRowHtml(s, { filter, total = false }) {
  const goal = s.goal_s || 0;
  const done = s.done_s || 0;
  const expected = s.expected_s || 0;
  const scale = Math.max(goal, done, 1);
  const fill = Math.min(100, (done / scale) * 100).toFixed(1);
  const tick = Math.min(100, (expected / scale) * 100).toFixed(1);
  const behind = s.state === "behind";
  const name = total ? t("Total") : sportLabel(s.family);
  const label = [
    t("{sport}: {done} of {total} h done, {expected} h expected by now", { sport: name, done: hours(done), total: hours(goal), expected: hours(expected) }),
    s.state ? t(SPORT_STATE[s.state]) : "",
  ].filter(Boolean).join(", ");
  const icon = total ? `<span class="wv-sigma" aria-hidden="true">Σ</span>` : `<span class="sport-icon" aria-hidden="true">${sportIcon(sportKey(s.family))}</span>`;
  const mark = behind ? statusIcon("behind") : s.state ? calIcon("done", t(SPORT_STATE[s.state]), { cls: "cal-status is-ok" }) : "";
  const body = `${icon}<span class="wv-track" aria-hidden="true"><span class="wv-fill" style="width:${fill}%"></span><span class="wv-tick" style="left:${tick}%"></span></span>
    <span class="wv-num">${mark}<span>${esc(t("{done} / {total} h", { done: hours(done), total: hours(goal) }))}</span></span>`;
  const state = s.state ? ` data-state="${esc(s.state)}"` : "";
  if (total) return `<li><span class="wv-sport is-total"${state} role="img" aria-label="${esc(label)}">${body}</span></li>`;
  const key = sportKey(s.family);
  return `<li><button type="button" class="wv-sport" data-wv-filter="${esc(key)}" data-sport="${esc(key)}"${state} aria-pressed="${filter === key}" aria-label="${esc(label)}">${body}</button></li>`;
}

function planDoneHtml(progress, filter) {
  const sports = sportsWithPlan(progress);
  if (!sports.length) return "";
  const total = progress.totals || {};
  return `<ul class="plain wv-sports" aria-label="${esc(t("Plan against done"))}">
      ${sportRowHtml(total, { filter, total: true })}
      ${sports.map((s) => sportRowHtml(s, { filter })).join("")}
    </ul>
    <p class="sub wv-key"><span class="wv-key-fill" aria-hidden="true"></span> ${esc(t("done"))} <span class="wv-key-tick" aria-hidden="true"></span> ${esc(t("where you would be now"))} <span class="wv-key-hatch" aria-hidden="true"></span> ${esc(t("hatched: behind"))}</p>`;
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
    const when = [weekday(e.date), Number(e.date.slice(8)), e.start_time].filter(Boolean).join(" ");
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

/** Every item of a day, in one shape: kind, sport, title, time, origin, status. A planned
 * session an item of the day carries is that item, once (#424 phase d2). */
export function dayItems(day, data, { today, missing = new Set() }) {
  const out = [];
  for (const r of data.races.filter((x) => x.date === day.date)) {
    out.push({ kind: "race", sport: r.sport, title: r.title || t("Race"), id: r.id, origin: "own" });
  }
  const events = eventsOn(day.date, data);
  const carriers = carriersOn(events);
  const planOf = new Map(day.planned.filter((p) => carriers.has(p.session_id) && !(p.done || []).length).map((p) => [p.session_id, p]));
  for (const e of events) {
    const waiting = e.runsynergy && e.rs_role === "athlete" && e.kind === "group_training" && e.date >= today;
    const workout = planOf.get(e.workout_id);
    out.push({ kind: e.kind || "other", sport: e.sport, title: e.title, time: e.start_time, minutes: e.duration_min, seconds: workout?.planned_s, id: e.id, origin: e.origin || (e.runsynergy ? "runsynergy" : "own"), status: waiting ? "waiting" : "" });
  }
  for (const p of day.planned) {
    if (planOf.has(p.session_id)) continue;
    const did = (p.done || [])[0];
    const done = p.status === "done" || p.status === "changed";
    out.push({
      id: planItemId(p, data, carriers),
      kind: "workout",
      sport: sportKey(p.sport),
      plan: true,
      title: p.title || did?.name || sportLabel(p.sport),
      seconds: did?.moving_s ?? p.planned_s,
      startUtc: did?.start_utc,
      origin: "plan",
      status: done ? "done" : missing.has(p.session_id) ? "no_watch" : "",
      session: p,
      activity: did?.id,
      date: day.date,
    });
  }
  for (const d of day.done) {
    out.push({ kind: "workout", sport: sportKey(d.sport), plan: true, title: d.name || sportLabel(d.sport), seconds: d.moving_s, startUtc: d.start_utc, origin: "own", status: "done", activity: d.id });
  }
  return out;
}

/** One item as a row: its sport, title, time and icons; a tap opens it. `style` places it (the
 * Day view's time line, #466). */
export function itemHtml(item, { canEdit, data, style = "" }) {
  const sport = item.plan ? `<span class="sport-icon" role="img" aria-label="${esc(sportLabel(item.sport))}" title="${esc(sportLabel(item.sport))}">${sportIcon(item.sport)}</span>` : sportIconHtml(item.sport) || `<span aria-hidden="true"></span>`;
  const meta = [item.time, isNum(item.seconds) && item.seconds > 0 ? hoursMinutes(item.seconds) : ""].filter(Boolean).join(" · ");
  const icons = `<span class="wv-icons">${item.kind === "workout" ? "" : kindIcon(item.kind)}${originIcon(item.origin)}${statusIcon(item.status)}</span>`;
  const text = `<span class="wv-title">${esc(item.title)}${meta ? `<span class="sub wv-meta">${esc(meta)}</span>` : ""}</span>`;
  const head = `<span class="wv-bar" data-kind="${esc(item.kind)}" aria-hidden="true"></span>${sport}${text}${icons}`;
  const attrs = `class="wv-item" data-kind="${esc(item.kind)}" data-sport="${esc(sportKey(item.sport || "other"))}"${item.status ? ` data-status="${esc(item.status)}"` : ""}${style ? ` style="${esc(style)}"` : ""}`;
  if (item.id && canEdit) {
    return `<li ${attrs}><button type="button" class="wv-open" data-item-open="${esc(item.id)}" aria-label="${esc(t("Open {name}", { name: item.title }))}">${head}</button></li>`;
  }
  if (item.activity) {
    return `<li ${attrs}><a class="wv-open" href="#/activity/${encodeURIComponent(item.activity)}">${head}</a></li>`;
  }
  // A workout that does not open the sheet (a shared view, or a plan VibeSynergy does not
  // lead) still folds open on its text.
  const p = item.session;
  if (p?.description) {
    return `<li ${attrs}><details class="wv-workout" name="wv-item"><summary class="wv-open">${head}</summary>
      ${workoutHtml(p.description)}</details></li>`;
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
  return items.reduce((sum, i) => sum + (isNum(i.seconds) ? i.seconds : 0), 0);
}

function iconRow(items) {
  const seen = [...new Set(items.map((i) => i.sport).filter(Boolean))];
  return `<span class="wv-day-icons" aria-hidden="true">${seen.map((s) => `<span class="sport-icon">${sportIcon(sportKey(s))}</span>`).join("")}</span>`;
}

function dayHtml(day, items, ctx) {
  const { today, group, open, canEdit, data, dayLinks } = ctx;
  const isToday = day.date === today;
  const seconds = sumSeconds(items);
  const allDone = items.length && day.date < today && items.every((i) => i.status === "done" || !i.plan);
  const head = `<span class="wv-day-name">${esc(weekday(day.date))} ${esc(String(Number(day.date.slice(8))))}</span>${isToday ? ` <span class="chip planned">${esc(t("Today"))}</span>` : ""}
    ${iconRow(items)}<span class="sub wv-day-hours">${esc(seconds ? hoursText(seconds) : items.length ? items[0].title : t("Rest"))}${allDone ? statusIcon("done") : ""}</span>`;
  const body = items.length
    ? `<ul class="plain wv-items">${items.map((i) => itemHtml(i, { canEdit, data })).join("")}</ul>`
    : `<p class="sub">${esc(ctx.filter ? t("Nothing in this sport") : t("Rest"))}</p>`;
  // Every day leads to its Day view (#466).
  const link = dayLinks ? `<p class="wv-day-link">${dayLinkHtml(day.date)}</p>` : "";
  return `<li class="wv-day${isToday ? " is-today" : ""}${day.date < today ? " is-past" : ""}" data-day="${day.date}"${isToday ? ' aria-current="date"' : ""}>
    <details name="${esc(group)}"${open ? " open" : ""}><summary aria-label="${esc(longDate(day.date))}">${head}</summary>${body}${link}</details></li>`;
}

function pastLineHtml(days, perDay, ctx) {
  const items = days.flatMap((d) => perDay.get(d.date));
  const first = weekday(days[0].date);
  const last = weekday(days.at(-1).date);
  const span = days.length > 1 ? `${first}–${last}` : first;
  const ok = items.length && items.every((i) => i.status === "done" || !i.plan);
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
 * columns, every day open).
 */
export function weekViewHtml(week, { today, compact = false, list = false, wide = false, canEdit = false, filter = "", dayLinks = true }) {
  const { start, data, progress, planning } = week;
  const planWeek = (planning?.plan?.weeks || []).find((w) => w.start === start);
  const thisWeek = start <= today && today <= addDays(start, 6);
  const missing = new Set((planning?.horizon?.missing || []).map((m) => m.session_id));
  const conclusion = conclusionText(progress);
  const watch = thisWeek && canEdit ? watchRowHtml(planning?.horizon) : "";
  const group = thisWeek ? groupRowHtml(groupWaiting(data, today), canEdit) : "";
  const perDay = new Map(data.days.map((d) => [d.date, dayItems(d, data, { today, missing }).filter((i) => !filter || sportKey(i.sport || "other") === filter)]));
  const allOpen = list || wide;
  const ctx = { today, canEdit, data, filter, dayLinks };
  const days = data.days.filter((d) => d.date >= start && d.date <= addDays(start, 6));
  const past = compact && thisWeek ? days.filter((d) => d.date < today) : [];
  const rows = [
    past.length ? pastLineHtml(past, perDay, { ...ctx, group: "wv-day" }) : "",
    ...days.filter((d) => !past.includes(d)).map((d) => dayHtml(d, perDay.get(d.date), {
      ...ctx,
      // One open at a time, today first; in Overview and on a wide screen each day is its
      // own group, so every day can be open.
      group: allOpen ? `wv-day-${d.date}` : "wv-day",
      open: allOpen ? !(list && d.date < today) || wide : d.date === today,
    })),
  ].join("");
  const chip = filter
    ? `<p class="wv-filter"><button type="button" class="btn small" data-wv-filter="" aria-label="${esc(t("Show every sport"))}">${esc(t("Filter: {sport}", { sport: sportLabel(filter) }))} <span aria-hidden="true">✕</span></button></p>`
    : "";
  return `<div class="week-view${compact ? " is-compact" : ""}${wide ? " is-wide" : ""}" data-week-view>
    <div class="wv-summary">
      ${weekBarHtml(start, data, planWeek)}
      ${conclusion ? `<p class="wv-conclusion">${esc(conclusion)}</p>` : ""}
      ${planDoneHtml(progress, filter)}
      ${watch}
      ${group}
      ${compact ? "" : iconLegendHtml()}
    </div>
    ${chip}
    <ol class="plain wv-days" aria-label="${esc(t("Days of the week"))}">${rows}</ol>
  </div>`;
}

/** Draw the week into `host` and redraw it when a sport row filters it. */
export function bindWeekView(host, week, options, { onDraw = () => {} } = {}) {
  let filter = options.filter || "";
  const draw = () => {
    host.innerHTML = weekViewHtml(week, { ...options, filter });
    onDraw(host);
  };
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
