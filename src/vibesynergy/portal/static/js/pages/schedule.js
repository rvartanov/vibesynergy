// Plan → Calendar (#247, #424): a month or a week, each as a grid or as a list (Overview).
// The week is the week view (week_view.js, #424 phase c), the same as the "This week" tile on
// Today: the week's text, the conclusion, plan against done per sport, the watch check, a
// group training waiting for you, then the days (Grid: today open; Overview: every coming
// day open; a wide screen: seven columns, all open). The month grid: each session a bar in
// its sport's colour (solid when done, dashed when still planned) with a short title from
// 900px wide, and below it the day you pick: the weather, what you did and what is planned,
// each opening the item sheet (#424 phase d2: moved or skipped there), and what was
// skipped, with Put back (session_edit.js). Month + Overview
// is the month day by day, with the week's bar where each week starts; Today scrolls to
// today. The calendar remembers the last view on this device; without one a phone opens on
// the week, a wider screen on the month. The month and year in the header open a mini
// calendar to jump (date_picker.js). Arrow keys move the selected day of the month (← → a
// day, ↑ ↓ a week); the day stays in the address so a reload keeps it. Weather comes from
// Garmin or Open-Meteo: per outdoor session at its start and hour, and a forecast for the
// coming days. Calendar items and races (#424 phase b) show in their kind's colour; "+"
// (bottom right), "+ Add" in a day, or a tap on the chosen day again opens a new item sheet
// on that day (calendar_item.js); a tap on an item opens its sheet, a workout of the plan too.
import { summarySpan, workoutLine } from "../accordion.js";
import { mountSeasonChart } from "../season_chart_load.js";
import { get } from "../api.js";
import { addDays, clockOfText, distanceUnit, esc, hoursMinutes, isNum, isoDay, isoToday, longDate, metresPerUnit, mondayOf, monthYear, number, parseDay, userDate, weekday, weekStartOf } from "../format.js";
import { N, t } from "../i18n.js";
import { sportIcon, sportKey, sportLabel } from "../symbols.js";
import { complianceChip } from "../compliance.js";
import { richTextHtml } from "../rich_text.js";
import { plainName } from "../workout_read.js";
import { workoutHtml } from "../workout_text.js";
import { weatherHtml } from "../weather_day.js";
import { bindSessionEdits, skippedHtml } from "../session_edit.js";
import { bindDatePicker, datePickerButtonHtml } from "../date_picker.js";
import { bindAskSteps, bindWatchRetry } from "../garmin_watch.js";
import { bindWeekView, carriersOn, isDone, loadWeek, openEvents, planItemId, planWeekWords, progressLinkHtml, weekBarHtml } from "../week_view.js";
import { planBarsHtml } from "../plan_bars.js";
import { bindDaySwipe, dayViewHtml, loadDay, nowMinutes } from "../day_view.js";
import { TWICE_LABEL, keyIcon, kindIcon, twiceIcon } from "../calendar_icons.js";
import { NOTE_ICON, mountNotice, offerKeptItem, openItemSheet } from "../calendar_item.js";
import { sportIconHtml } from "../calendar_sport.js";

// The item sheet (#424 phase b): after a save or delete the calendar draws itself again.
function reloadCalendar() {
  const next = new URLSearchParams(location.hash.split("?")[1] || "");
  next.set("changed", String(Date.now()));
  location.hash = `#/schedule?${next}`;
}

function openSheet(options) {
  return openItemSheet({ ...options, done: reloadCalendar });
}

const STATUS = {
  done: ["success", N("Done")],
  changed: ["advice", N("Changed")],
  missed: ["warning", N("Missed")],
  today: ["planned", N("Today")],
  upcoming: ["planned", N("Planned")],
};
// Two choices: the span (a month, a week or a day) and how it shows (a grid, or a list:
// Overview). The day is the Day view (day_view.js, #466): a time line, or a list.
const SPANS = [
  ["day", N("Day")],
  ["week", N("Week")],
  ["month", N("Month")],
];
const LAYOUTS = [
  ["grid", N("Grid")],
  ["list", N("Overview")],
];
// The last view (span and layout), kept on this device (#424).
const KEEP = "vibesynergy-calendar-view";
const MAX_BARS = 4;

// The first and last day of the month of `day`.
function monthOf(day) {
  const first = `${day.slice(0, 7)}-01`;
  const d = parseDay(first);
  return { start: first, end: isoDay(new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 0))) };
}

function rangeFor(view, anchor) {
  if (view === "day") return { start: anchor, end: anchor };
  // The week view is the training week, Monday to Sunday in every region: its plan, its hours
  // and its columns. Only the month's grid starts on the region's first weekday (#436).
  if (view === "week") {
    const start = mondayOf(anchor);
    return { start, end: addDays(start, 6) };
  }
  const { start, end } = monthOf(anchor);
  return { start: weekStartOf(start), end: addDays(weekStartOf(end), 6) };
}

function km(m) {
  return isNum(m) && m > 0 ? `${number(m / metresPerUnit(), 1)} ${distanceUnit()}` : "";
}

// One entry per session: planned sessions that were done count as done. Each has what the
// cell can write next to its bar: a title, the time and the distance.
export function bars(day, races, events = []) {
  // A race or item with a sport shows its icon before the title (#424 sport addendum).
  const out = races.filter((r) => r.date === day.date).map((r) => ({ state: "race", sport: "other", icon: r.sport, title: r.title || t("Race") }));
  // Calendar items (#424 phase b): a bar in their kind's colour; a note is quieter (outlined,
  // with a note icon) because it does nothing to load or plan.
  // A planned session an item carries is that item, once (#424 phase d2): done or missed it
  // has the bar that says so, under the item's name.
  const shown = eventsOn(day, { events });
  const carriers = carriersOn(shown);
  const past = new Set(day.planned.filter((p) => isDone(p) || p.status === "missed").map((p) => p.session_id));
  for (const e of shown) {
    if (!past.has(e.workout_id)) out.push({ state: "event", kind: e.kind || "other", sport: "other", icon: e.sport, title: e.title });
  }
  for (const p of day.planned) {
    const carrier = carriers.get(p.session_id);
    if (carrier && !past.has(p.session_id)) continue;
    const state = p.status === "done" || p.status === "changed" ? "done" : p.status === "missed" ? "missed" : "planned";
    const did = (p.done || [])[0];
    out.push({ state, key: Boolean(p.key), tentative: Boolean(p.tentative), sport: sportKey(p.sport), title: carrier?.title || p.title || did?.name || sportLabel(p.sport), seconds: did?.moving_s ?? p.planned_s, distance: did?.distance_m ?? p.distance_m });
  }
  for (const d of day.done) out.push({ state: "done", sport: sportKey(d.sport), title: d.name || sportLabel(d.sport), seconds: d.moving_s, distance: d.distance_m, twice: d.recorded_twice });
  return out;
}

const STATE_WORD = { done: N("done"), planned: N("planned"), missed: N("missed"), race: N("race"), event: N("calendar item") };
// Beyond the plan horizon a session is planned, but your AI coach can still change it (#229).
const TENTATIVE = N("planned, can still change");

// A session in a cell: its bar and, where the view has room (the week, and the month on a
// wide screen; see .sched-item in design.css), its title, time and distance. The full
// title is in the tooltip and in the cell's name.
function itemHtml(b) {
  const time = isNum(b.seconds) && b.seconds > 0 ? hoursMinutes(b.seconds) : "";
  const dist = km(b.distance);
  const tip = [b.title, time, dist, t(b.tentative ? TENTATIVE : STATE_WORD[b.state]), b.twice ? t(TWICE_LABEL) : ""].filter(Boolean).join(" · ");
  const mark = b.tentative ? " data-tentative" : "";
  const kind = b.kind ? ` data-kind="${esc(b.kind)}"` : "";
  const icon = b.kind === "other" ? NOTE_ICON : sportIconHtml(b.icon);
  return `<span class="sched-item" data-sport="${esc(b.sport)}" data-state="${b.state}"${kind} title="${esc(tip)}"><span class="sched-bar" data-sport="${esc(b.sport)}" data-state="${b.state}"${kind}${mark}></span><span class="sched-title">${icon}${esc(b.title)}${keyIcon(b.key, 12)}${twiceIcon(b.twice)}</span>${time || dist ? `<span class="sched-meta">${esc(time)}${time && dist ? `<span class="sched-dist"> · ${esc(dist)}</span>` : esc(dist)}</span>` : ""}</span>`;
}

function cellHtml(day, { today, month, selected, races, events }) {
  const items = bars(day, races, events);
  const outside = month && day.date.slice(0, 7) !== month;
  const shown = items.slice(0, MAX_BARS).map(itemHtml).join("");
  const more = items.length > MAX_BARS ? `<span class="sched-more">+${items.length - MAX_BARS}</span>` : "";
  const done = items.filter((b) => b.state === "done").length;
  const planned = items.filter((b) => b.state === "planned").length;
  const label = [
    longDate(day.date),
    done ? t("{n} done", { n: done }) : "",
    planned ? t("{n} planned", { n: planned }) : "",
    items.some((b) => b.tentative) ? t(TENTATIVE) : "",
    items.some((b) => b.state === "race") ? t("race") : "",
    ...items.map((b) => (b.key ? `${b.title} (${t("Key workout")})` : b.title)),
  ].filter(Boolean).join(", ");
  const cls = ["sched-cell", day.date === today ? "is-today" : "", outside ? "is-outside" : ""].filter(Boolean).join(" ");
  return `<button type="button" class="${cls}" data-day="${day.date}" aria-pressed="${day.date === selected}" aria-label="${esc(label)}" tabindex="${day.date === selected ? 0 : -1}"${day.date === today ? ' aria-current="date"' : ""}>
    <span class="sched-num"><span class="sched-wd">${esc(weekday(day.date))} </span>${esc(String(Number(day.date.slice(8))))}</span>
    <span class="sched-bars">${shown}${more}</span></button>`;
}

// The week below the month grid: its title, load and activity count, and plan against done as
// the same bars as the week view (plan_bars.js, compact), filled in when the week's progress
// has arrived. Without a plan there are no bars, so the time done stays as a figure.
export function weekSummaryHtml(start, data, uid = "sched") {
  const s = data.week_summary?.[start];
  const week = data.weeks.find((w) => w.start === start);
  const words = planWeekWords(week);
  const { name, meta } = words;
  // The week's one planned total, as the week view and the chart count it.
  const goal = data.week_goal_s?.[start];
  const hours = goal ? hoursMinutes(goal) : words.hours;
  const title = (name ? [name, meta, hours].filter(Boolean).join(" · ") : week?.title) || t("Week of {date}", { date: longDate(start) });
  const facts = [
    [t("Time"), hoursMinutes(s?.time_s || 0), "data-sched-time"],
    // Unknown load (no power, pace or heart rate to count it from) is a dash, never a zero.
    [t("Load"), isNum(s?.load) ? number(s.load) : "—", ""],
    [t("Activities"), number(s?.count || 0), ""],
  ];
  return `<section class="card sched-summary" aria-labelledby="${uid}-week-title">
    <h2 id="${uid}-week-title">${esc(title)}</h2>
    <dl class="sched-facts">${facts.map(([k, v, mark]) => `<div ${mark}><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>
    ${week?.note ? `<details class="collapsible sched-note"><summary>${esc(t("Week note"))}</summary><div class="plan-note">${richTextHtml(week.note)}</div></details>` : ""}</section>`;
}

// A week's plan against done, fetched once per week and kept while the page is drawn.
function progressLoader() {
  const seen = new Map();
  return (start) => {
    if (!seen.has(start)) seen.set(start, get("schedule/progress", { week: start }).then((r) => r.data, () => null));
    return seen.get(start);
  };
}

// Plan against done of the running week, at the top of the month (grid and Overview): one
// closed row, its summary the hours done against the plan. Hidden without a plan or when the
// month shown does not hold this week.
function nowBarsHtml() {
  return `<details class="collapsible card sched-now-bars" data-sched-now data-open-key="sched-now-bars" hidden><summary><h2>${esc(t("Plan against done this week"))}</h2> <span class="sub" data-sched-now-sum></span></summary>
    <div data-sched-now-bars></div></details>`;
}

async function fillNowBars(root, start, load) {
  const fold = root.querySelector("[data-sched-now]");
  if (!fold) return;
  const progress = await load(start);
  if (!fold.isConnected) return;
  const html = planBarsHtml(progress, { compact: true, label: t("Plan against done, week of {date}", { date: longDate(start) }) });
  fold.querySelector("[data-sched-now-bars]").innerHTML = html ? html + (root.dataset.canEdit === "1" ? progressLinkHtml() : "") : "";
  fold.hidden = !html;
  const total = progress?.totals;
  fold.querySelector("[data-sched-now-sum]").textContent = html && isNum(total?.goal_s) && total.goal_s > 0 ? t("{done} / {total} {unit}", { done: number((total.done_s || 0) / 3600, 1), total: number(total.goal_s / 3600, 1), unit: t("h") }) : "";
}

function statsLine(x) {
  return [isNum(x.moving_s) ? hoursMinutes(x.moving_s) : "", km(x.distance_m), isNum(x.load) ? t("load {n}", { n: number(x.load) }) : "", isNum(x.avg_hr) ? `${number(x.avg_hr)} bpm` : "", x.recorded_twice ? t(TWICE_LABEL) : ""].filter(Boolean).join(" · ");
}

// `open`: the id of the item the session belongs to (a club training), to open from here.
function doneCard(x, plan = null, open = "") {
  const line = statsLine(x);
  const planned = plan ? `<div class="sub">${open ? `<button class="linkish item-open" type="button" data-item-open="${esc(open)}" aria-label="${esc(t("Open {name}", { name: plainName(plan.title) }))}">` : ""}${esc(t("Planned: {title}", { title: plainName(plan.title) }))}${open ? "</button>" : ""} ${complianceChip(x.compliance, x.compliance_source)}${plan.status === "changed" ? ` <span class="chip advice">${esc(t("Changed"))}</span>` : ""}</div>` : "";
  return `<li class="sched-entry" data-sport="${esc(sportKey(x.sport))}"><span class="sport-icon">${sportIcon(sportKey(x.sport))}</span>
    <div><a href="#/activity/${encodeURIComponent(x.id)}">${esc(x.name || plan?.title || "")}</a>${line ? `<div class="sub">${esc(line)}</div>` : ""}${planned}<div class="sub sched-act-weather" data-weather-for="${esc(x.id)}"></div></div></li>`;
}

// The holder of a brick or triathlon: one entry, the parts folded inside. The parts
// count for their own sport; the holder adds nothing to the totals.
function multisportCard(h, partsHtml) {
  const facts = [isNum(h.moving_s) ? hoursMinutes(h.moving_s) : "", t("{n} parts", { n: h.parts.length })].filter(Boolean).join(" · ");
  return `<li class="sched-entry is-multisport" data-sport="${esc(sportKey(h.sport))}"><span class="sport-icon">${sportIcon(sportKey(h.sport))}</span>
    <div><details class="collapsible sched-multi" open><summary><b>${esc(h.name || t("Multisport"))}</b> <span class="sub">${esc(t("Multisport"))} · ${esc(facts)}</span></summary>
      <ul class="plain sched-list sched-parts">${partsHtml}</ul></details>
      ${h.id ? `<a class="sub" href="#/activity/${encodeURIComponent(h.id)}">${esc(t("Open the multisport"))}</a>` : ""}</div></li>`;
}

// A planned session; `open` is the id that opens it in the item sheet (#424 phase d2), where
// it is moved or skipped.
function plannedCard(p, open = "") {
  const [tone, label] = p.tentative ? ["planned", TENTATIVE] : STATUS[p.status] || ["", ""];
  const facts = [isNum(p.planned_s) ? hoursMinutes(p.planned_s) : "", km(p.distance_m)].filter(Boolean).join(" · ");
  const details = p.description ? `<details class="collapsible sched-details" name="sched-workouts"><summary>${esc(t("Workout details"))} ${summarySpan(workoutLine(p.description, p.sport))}</summary>${workoutHtml(p.description, p.sport)}</details>` : "";
  const title = open
    ? `<button class="linkish item-open" type="button" data-item-open="${esc(open)}" aria-label="${esc(t("Open {name}", { name: plainName(p.title) }))}"><b>${esc(plainName(p.title))}</b></button>`
    : `<b>${esc(plainName(p.title))}</b>`;
  const mark = keyIcon(p.key);
  return `<li class="sched-entry is-planned" data-sport="${esc(sportKey(p.sport))}"><span class="sport-icon">${sportIcon(sportKey(p.sport))}</span>
    <div>${title}${mark ? ` ${mark}` : ""}${label ? ` <span class="chip ${tone}">${esc(t(label))}</span>` : ""}${facts ? `<div class="sub">${esc(facts)}</div>` : ""}${details}</div></li>`;
}

// What a day holds: its races and events, what was done and what is planned (with Move and
// Skip where you can change it), and what was skipped. The grid's day panel and every day of
// the list (Overview) show the same.
function racesOn(day, data) {
  return data.races.filter((r) => r.date === day.date);
}

function eventsOn(day, data) {
  return (data.events || []).filter((e) => e.date <= day.date && day.date < (e.end || addDays(e.date, 1)));
}

// Nothing on the day: no race or event, nothing done, planned or skipped.
function isRest(day, data) {
  return !day.planned.length && !day.done.length && !(day.skipped || []).length && !racesOn(day, data).length && !eventsOn(day, data).length;
}

export function dayBodyHtml(day, { data, canEdit = false }) {
  // A race or calendar item opens its sheet (#424 phase b), a date of a repeating one as
  // that date; a note looks quieter, an item from RunSynergy says so.
  const eventLink = (id, cls, text, { kind = "", from = false, sport = "", missed = false } = {}) => {
    // The kind is an icon with a name, never a word (#459); a workout's sport says it already.
    const icon = kind ? `${kindIcon(kind)}${kind === "other" ? "" : sportIconHtml(sport)}` : sportIconHtml(sport);
    const source = `${from ? ` <span class="sub">${esc(t("From RunSynergy"))}</span>` : ""}${missed ? ` <span class="chip ${STATUS.missed[0]}">${esc(t(STATUS.missed[1]))}</span>` : ""}`;
    const data = kind ? ` data-kind="${esc(kind)}"` : "";
    return id && canEdit
      ? `<p><button class="${cls} item-open" type="button" data-item-open="${esc(id)}"${data} aria-label="${esc(t("Open {name}", { name: text }))}">${icon}${esc(text)}</button>${source}</p>`
      : `<p><span class="${cls}"${data}>${icon}${esc(text)}</span>${source}</p>`;
  };
  const events = eventsOn(day, data);
  const carriers = carriersOn(events);
  const missed = new Set(day.planned.filter((p) => p.status === "missed").map((p) => p.session_id));
  const races = [
    ...racesOn(day, data).map((r) => eventLink(r.id, "chip race", r.priority ? `${r.priority} · ${r.title}` : r.title, { sport: r.sport })),
    ...openEvents(day, events).map((e) => eventLink(e.id, "chip cal-item", [clockOfText(e.start_time), e.title].filter(Boolean).join(" "), { kind: e.kind || "other", from: e.runsynergy, sport: e.sport, missed: missed.has(e.workout_id) })),
  ].join("");
  // A planned session that was done shows once: the activity, with what was planned.
  // A multisport is one holder with its parts inside; a part keeps what was planned.
  const entries = [...day.planned.flatMap((p) => (p.done || []).map((d) => ({ d: { ...d, sport: d.sport || p.sport }, p }))), ...day.done.map((d) => ({ d, p: null }))];
  const itemOf = (p) => (canEdit && carriers.get(p?.session_id)?.id) || "";
  const holders = day.multisport || [];
  const inHolder = new Set(holders.flatMap((h) => h.parts));
  const partCard = new Map(entries.filter(({ d }) => inHolder.has(d.id)).map(({ d, p }) => [d.id, doneCard(d, p, itemOf(p))]));
  const done = [
    ...holders.map((h) => multisportCard(h, h.parts.map((id) => partCard.get(id) || "").join(""))),
    ...entries.filter(({ d }) => !inHolder.has(d.id)).map(({ d, p }) => doneCard(d, p, itemOf(p))),
  ];
  // Every planned session opens the item sheet (#424 phase d2); one an item of the day
  // carries is that item, shown once.
  const open = (p) => (canEdit ? planItemId(p, data, carriers) : "");
  // A planned brick is one holder with its ride and run, while neither is done yet.
  const brickParts = new Set();
  const brickCards = (day.planned_multisport || []).filter((b) => b.parts.every((i) => !(day.planned[i].done || []).length)).map((b) => {
    b.parts.forEach((i) => brickParts.add(i));
    const inner = b.parts.map((i) => plannedCard(day.planned[i], open(day.planned[i]))).join("");
    return `<li class="sched-entry is-planned is-multisport" data-sport="brick"><span class="sport-icon">${sportIcon("brick")}</span>
      <div><details class="collapsible sched-multi" open><summary><b>${esc(b.title)}</b> <span class="sub">${esc(t("Multisport"))} · ${esc(hoursMinutes(b.planned_s))}</span></summary>
        <ul class="plain sched-list sched-parts">${inner}</ul></details></div></li>`;
  });
  const planned = [...brickCards, ...day.planned.filter((p, i) => !brickParts.has(i) && !(p.done || []).length && !carriers.has(p.session_id)).map((p) => plannedCard(p, open(p)))];
  // A skipped session, with Put back or why it cannot be put back (#330).
  const skipped = canEdit && data.editable ? (day.skipped || []).map((s) => skippedHtml(s)) : [];
  return `${races}
    ${done.length ? `<h3>${esc(t("Done"))}</h3><ul class="plain sched-list">${done.join("")}</ul>` : ""}
    ${planned.length ? `<h3>${esc(t("Planned"))}</h3><ul class="plain sched-list">${planned.join("")}</ul>` : ""}
    ${!done.length && !planned.length && !races ? `<p class="sub">${esc(t("Rest"))}</p>` : ""}
    ${skipped.length ? `<h3>${esc(t("Skipped"))}</h3><ul class="plain sched-list">${skipped.join("")}</ul>` : ""}
    ${canEdit ? `<p class="actions"><button class="btn small" type="button" data-item-new="${day.date}" aria-label="${esc(t("Add to {date}", { date: longDate(day.date) }))}">${esc(t("+ Add"))}</button></p>` : ""}`;
}

function dayPanelHtml(day, { data, weather, canEdit = false, uid = "sched" }) {
  if (!day) return "";
  return `<section class="card sched-panel" aria-labelledby="${uid}-day-title" aria-live="polite">
    <div class="sched-panel-head"><h2 id="${uid}-day-title">${esc(longDate(day.date))}</h2>
      <a href="#/dashboard/${day.date}">${esc(t("Open the day"))}</a></div>
    ${day.date >= data.today ? weatherHtml((weather?.days || []).find((w) => w.date === day.date), weather?.location) : ""}
    ${dayBodyHtml(day, { data, canEdit })}
  </section>`;
}

// The weather of the day's outdoor sessions, fetched when you open the day (kept per day).
const activityWeather = new Map();
async function fillActivityWeather(view, date) {
  const slots = view.querySelectorAll("[data-weather-for]");
  if (!slots.length) return;
  if (!activityWeather.has(date)) {
    activityWeather.set(date, get("schedule/weather", { date }).then((r) => r.data.activities || [], () => []));
  }
  const found = await activityWeather.get(date);
  for (const slot of slots) {
    if (!slot.isConnected) continue;
    const hit = found.find((x) => x.id === slot.dataset.weatherFor);
    const label = hit?.place ? t("Weather in {place}", { place: hit.place }) : t("Weather");
    slot.textContent = hit ? `${label}: ${hit.line}` : "";
  }
}

// The month's grid of days with its weekday head and legend.
function gridHtml(data, { month, today, selected, title }) {
  const cells = data.days.map((d) => cellHtml(d, { today, month, selected, races: data.races, events: data.events })).join("");
  return `<div class="sched-grid-wrap">
      <div class="sched-grid sched-head" aria-hidden="true">${data.days.slice(0, 7).map((d) => `<span>${esc(weekday(d.date))}</span>`).join("")}</div>
      <div class="sched-grid" role="group" aria-label="${esc(title)}">${cells}</div>
      <p class="sub sched-legend"><span class="sched-bar" data-state="done" data-sport="run"></span> ${esc(t("done"))} <span class="sched-bar" data-state="planned" data-sport="run"></span> ${esc(t("planned"))} <span class="sched-bar" data-state="missed" data-sport="run"></span> ${esc(t("missed"))}${data.days.some((d) => d.planned.some((p) => p.tentative)) ? ` <span class="sched-bar" data-state="planned" data-sport="run" data-tentative></span> ${esc(t(TENTATIVE))}` : ""}</p>
    </div>
    <div data-sched-week></div>
    <div data-sched-day></div>`;
}

// The days of `root`'s grid: tap or arrow to a day, and the week's totals and the day's panel
// show below it. The day goes into the address (`href(day)`) so a reload keeps it; the month in
// the chat has no address (`href` null) and draws itself again through `reload`.
function bindDays(root, { data, weather, meta, selected, href = null, reload = reloadCalendar, uid = "sched" }) {
  const buttons = [...root.querySelectorAll(".sched-cell")];
  const show = (date, { focus = false } = {}) => {
    selected = date;
    for (const b of buttons) {
      const on = b.dataset.day === date;
      b.setAttribute("aria-pressed", String(on));
      b.tabIndex = on ? 0 : -1;
      if (on && focus) b.focus();
    }
    const host = root.querySelector("[data-sched-week]");
    const start = mondayOf(date);
    if (host.dataset.start !== start) {
      host.dataset.start = start;
      host.innerHTML = weekSummaryHtml(start, data, uid);
    }
    root.querySelector("[data-sched-day]").innerHTML = dayPanelHtml(data.days.find((d) => d.date === date), { data, weather, canEdit: !meta?.data?.share, uid });
    if (href) history.replaceState(null, "", href(date));
    fillActivityWeather(root, date);
  };
  if (!buttons.some((b) => b.dataset.day === selected)) selected = buttons[0]?.dataset.day;
  show(selected);
  const grid = root.querySelector(".sched-grid[role=group]");
  grid.addEventListener("click", (event) => {
    const button = event.target.closest(".sched-cell");
    if (!button) return;
    // A tap on the chosen day again opens a new item on it (#424 phase b).
    if (button.dataset.day === selected && !meta?.data?.share) openItemSheet({ date: selected, opener: button, done: () => reload(selected) });
    else show(button.dataset.day);
  });
  bindSessionEdits(root.querySelector("[data-sched-day]"), {
    skipped: () => {
      if (href) location.hash = `${href(selected)}&changed=${Date.now()}`;
      else reload(selected);
    },
  });
  grid.addEventListener("keydown", (event) => {
    const move = { ArrowRight: 1, ArrowLeft: -1, ArrowDown: 7, ArrowUp: -7 }[event.key];
    if (!move) return;
    const i = buttons.findIndex((b) => b.dataset.day === selected);
    const target = buttons[i + move];
    if (target) {
      event.preventDefault();
      show(target.dataset.day, { focus: true });
    }
  });
}

// The view in the address, else the last one on this device, else the week on a phone and
// the month on a wider screen. The former `view=overview` (a year of weeks) is the month as a
// list now.
function viewFrom(query) {
  const asked = query.get("view");
  if (asked === "overview") return { mode: "month", list: true };
  if (SPANS.some(([id]) => id === asked)) return { mode: asked, list: query.get("list") === "1" };
  try {
    const kept = JSON.parse(localStorage.getItem(KEEP) || "null");
    if (kept && SPANS.some(([id]) => id === kept.mode)) return { mode: kept.mode, list: Boolean(kept.list) };
  } catch {
    // private window or a broken value: the default
  }
  return { mode: window.matchMedia("(max-width: 599px)").matches ? "week" : "month", list: false };
}

function keepView(view) {
  try {
    localStorage.setItem(KEEP, JSON.stringify(view));
  } catch {
    // private window: the default next time
  }
}

// The header of every view: back, the mini calendar (rule 41), forward, Today, the span
// (Month, Week) and the layout (Grid, Overview).
function navHtml({ mode, list, anchor, prev, next, today, href, label }) {
  const choice = (items, current, link, name) => `<span class="sched-views" role="group" aria-label="${esc(t(name))}">${items.map(([id, text]) => `<a class="btn" href="${link(id)}"${id === current ? ' aria-current="true"' : ""}>${esc(t(text))}</a>`).join("")}</span>`;
  return `<nav class="sched-nav" aria-label="${esc(t("Calendar"))}">
      <a class="btn" href="${href(prev)}" aria-label="${esc(t(mode === "day" ? "Previous day" : "Previous"))}" data-sched-prev>‹</a>
      ${datePickerButtonHtml(label, { mode })}
      <a class="btn" href="${href(next)}" aria-label="${esc(t(mode === "day" ? "Next day" : "Next"))}" data-sched-next>›</a>
      <a class="btn" href="${href(today)}" data-sched-today>${esc(t("Today"))}</a>
      ${choice(SPANS, mode, (id) => href(anchor, id), N("Period"))}
      ${choice(LAYOUTS, list ? "list" : "grid", (id) => href(anchor, mode, id === "list"), N("Show as"))}
    </nav>`;
}

// The day a pick in the mini calendar opens: today when it falls in the chosen month, else
// the first day of it.
function pickedDay(day, today, span) {
  return today.slice(0, span) === day.slice(0, span) ? today : day;
}

// A day of the Overview in one line: the sports, the time and how it went.
function daySummaryHtml(day, data, today) {
  const items = bars(day, data.races, data.events).filter((b) => b.state !== "event" || b.kind !== "other");
  const sports = [...new Set(items.map((b) => b.icon || (b.state === "race" ? "" : b.sport)).filter((sp) => sp && sp !== "other"))];
  const seconds = items.reduce((sum, b) => sum + (isNum(b.seconds) && (b.state === "done" || day.date >= today) ? b.seconds : 0), 0);
  const missed = items.filter((b) => b.state === "missed").length;
  const done = items.filter((b) => b.state === "done").length;
  const words = [
    items.some((b) => b.state === "race") ? t("race") : "",
    done ? t("{n} done", { n: done }) : "",
    missed ? t("{n} missed", { n: missed }) : "",
    !items.length ? t("Rest") : "",
  ].filter(Boolean).join(" · ");
  return `<span class="sched-list-icons" aria-hidden="true">${sports.map((sp) => sportIconHtml(sp)).join("")}</span>
    <span class="sub sched-list-sum">${esc([seconds ? hoursMinutes(seconds) : "", words].filter(Boolean).join(" · "))}</span>`;
}

// The list (Overview, #424): every day of the span below each other, each with what it holds.
function listHtml(data, { start, end, today, anchor = today, canEdit, title, planWeeks = null }) {
  const days = data.days.filter((d) => d.date >= start && d.date <= end).map((day) => {
    const current = day.date === today ? ' aria-current="date"' : "";
    const rest = isRest(day, data);
    // The month's Overview: the week's bar where each week starts (and on the first day).
    const first = mondayOf(day.date);
    const bar = planWeeks && (day.date === first || day.date === start) ? weekBarHtml(first, data, planWeeks.find((w) => w.start === first), { always: true }) : "";
    // Each day folded, its summary in the tile; today (and the day in the address) open.
    const open = day.date === today || day.date === anchor;
    return `${bar ? `<li class="sched-list-week">${bar}</li>` : ""}<li class="card sched-list-day${day.date === today ? " is-today" : ""}${rest ? " is-rest" : ""}" data-day="${day.date}"${current}>
      <details class="sched-list-fold"${open ? " open" : ""}><summary><h2 class="sched-list-date" tabindex="-1">${esc(longDate(day.date))}${day.date === today ? ` <span class="chip planned">${esc(t("Today"))}</span>` : ""}</h2>
      ${daySummaryHtml(day, data, today)}</summary>
      ${dayBodyHtml(day, { data, canEdit })}
      <p class="sched-list-link"><a href="#/dashboard/${day.date}">${esc(t("Open the day"))} <span aria-hidden="true">›</span></a></p></details></li>`;
  }).join("");
  return `<ol class="plain sched-day-list" aria-label="${esc(title)}" data-sched-list>${days}</ol>`;
}

// The Overview's top: the calendar's controls stay in view below the page header
// while the days scroll. The header's height varies (it wraps on a narrow screen), so the
// sticky offset follows it.
function keepBelowHeader(view) {
  const header = document.querySelector(".top");
  const set = () => {
    view.style.setProperty("--sched-sticky-top", `${header?.getBoundingClientRect().height || 0}px`);
    view.style.setProperty("--sched-sticky-h", `${view.querySelector("[data-sched-sticky]")?.getBoundingClientRect().height || 0}px`);
  };
  set();
  if (!view.dataset.stickyBound && typeof ResizeObserver !== "undefined" && header) {
    view.dataset.stickyBound = "1";
    new ResizeObserver(set).observe(header);
  }
}

// Scroll a day of the list into view at once (rule 5: not smooth) and put the focus on it.
function showListDay(view, day, { focus = false } = {}) {
  const row = view.querySelector(`.sched-list-day[data-day="${day}"]`);
  if (!row) return false;
  row.scrollIntoView({ block: "start", behavior: "instant" });
  if (focus) row.querySelector(".sched-list-date")?.focus({ preventScroll: true });
  return true;
}

export async function render(view, { query, meta, stale }) {
  const today = meta?.data?.today || isoToday();
  const share = Boolean(meta?.data?.share);
  const { mode, list } = viewFrom(query);
  keepView({ mode, list });
  const anchor = /^\d{4}-\d{2}-\d{2}$/.test(query.get("date") || "") ? query.get("date") : today;
  const href = (date, v = mode, l = list) => `#/schedule?view=${v}${l ? "&list=1" : ""}&date=${date}`;
  document.title = `${t("Calendar")} · ${t("Plan")} · VibeSynergy`;
  const grid = rangeFor(mode, anchor);
  // The list shows the month itself; the grid fills its first and last week.
  const span = list && mode === "month" ? monthOf(anchor) : grid;
  const week = mode === "week";
  const isDay = mode === "day";
  const monthly = mode === "month";
  // The week is the week view (#424 phase c), the same as the "This week" tile on Today.
  const load = progressLoader();
  const [weekData, monthData, weather, planning, dayData] = await Promise.all([
    week ? loadWeek(anchor) : null,
    monthly ? get("schedule", span).then((r) => r.data) : null,
    monthly ? get("weather").then((r) => r.data, () => null) : null,
    // The month's Overview: the plan's week number, phase and kind per week.
    monthly && list ? get("planning", { week: mondayOf(anchor), week_only: true }).then((r) => r.data, () => null) : null,
    isDay ? loadDay(anchor) : null,
  ]);
  if (stale()) return;
  const month = monthly ? anchor.slice(0, 7) : null;
  const a = parseDay(anchor);
  const step = week ? 7 : 1;
  const prev = monthly ? isoDay(new Date(Date.UTC(a.getUTCFullYear(), a.getUTCMonth() - 1, 1))) : addDays(anchor, -step);
  const next = monthly ? isoDay(new Date(Date.UTC(a.getUTCFullYear(), a.getUTCMonth() + 1, 1))) : addDays(anchor, step);
  const title = monthly ? monthYear(anchor, "long") : isDay ? longDate(anchor) : t("Week of {date}", { date: longDate(grid.start) });
  const now = isDay && anchor === today ? nowMinutes(dayData.timezone) : null;
  // The running week's plan against done on top of the month, when the month holds it.
  const showNow = monthly && mondayOf(today) <= (list ? span.end : grid.end) && addDays(mondayOf(today), 6) >= (list ? span.start : grid.start);
  const body = isDay
    ? dayViewHtml(dayData, { today, list, canEdit: !share, now })
    : week
    ? `<div data-week-host></div>${share ? "" : `<section class="card" aria-labelledby="sched-season"><h2 id="sched-season">${esc(t("This week in your season"))}</h2><div data-season-host></div></section>`}`
    : list
      ? listHtml(monthData, { ...span, today, anchor, canEdit: !share, title, planWeeks: planning?.plan?.weeks || [] })
      : gridHtml(monthData, { month, today, selected: anchor, title });
  view.innerHTML = `<div class="page-head"><div><h1>${esc(t("Calendar"))}</h1><p class="sub">${esc(title)}${list ? ` · ${esc(t("Overview"))}` : ""}</p></div></div>
    <div class="sched-sticky" data-sched-sticky>${navHtml({ mode, list, anchor, prev, next, today, href, label: isDay ? `${weekday(anchor)} ${userDate(anchor)}` : monthYear(anchor, "long") })}</div>
    <p class="sub" data-item-notice role="status" aria-live="polite"></p>
    ${showNow ? nowBarsHtml() : ""}
    ${body}
    ${share ? "" : `<button class="item-fab" type="button" data-item-fab aria-label="${esc(t("New calendar item"))}"><span aria-hidden="true">+</span></button>`}`;
  mountNotice(view.querySelector("[data-item-notice]"), { reload: reloadCalendar });
  if (!share) offerKeptItem(view, { done: reloadCalendar, before: view.querySelector("[data-item-notice]") });
  view.dataset.itemDay = anchor;
  view.dataset.canEdit = share ? "0" : "1";
  // The controls stay in view while the page scrolls, in every view.
  keepBelowHeader(view);
  if (showNow) fillNowBars(view, mondayOf(today), load);
  if (!share && !view.dataset.itemBound) {
    // The view stays between draws: bound once, the day from the latest draw or address.
    view.dataset.itemBound = "1";
    view.addEventListener("click", (event) => {
      const button = event.target.closest("[data-item-open], [data-item-new], [data-item-fab]");
      if (!button || !location.hash.startsWith("#/schedule")) return;
      const day = button.dataset.itemNew || new URLSearchParams(location.hash.split("?")[1] || "").get("date") || view.dataset.itemDay;
      if (button.dataset.itemOpen) openSheet({ id: button.dataset.itemOpen, opener: button });
      else openSheet({ date: day, time: button.dataset.itemTime || null, opener: button });
    });
  }
  bindDatePicker(view.querySelector("[data-date-pick]"), {
    mode,
    value: anchor,
    today,
    onPick: (day) => {
      location.hash = href(mode === "week" || isDay ? day : pickedDay(day, today, 7));
    },
  });
  if (isDay) {
    bindDay(view, { anchor, today, href, prev, next, query });
    return;
  }
  if (week) {
    const wide = window.matchMedia("(min-width: 900px)").matches;
    const host = view.querySelector("[data-week-host]");
    const phone = window.matchMedia("(max-width: 599px)").matches;
    const season = (again = false) => {
      if (!share) mountSeasonChart(view.querySelector("[data-season-host]"), { view: "near", around: mondayOf(anchor), calendar: true, open: true, again }, stale);
    };
    bindWeekView(host, weekData, { today, anchor, list, wide, phone, canEdit: !share, talk: meta?.data }, {
      onDraw: () => {
        bindAskSteps(host);
        bindWatchRetry(host);
      },
      onChange: () => season(true), // another target in the hours line
    });
    bindWeekToday(view, { today, href, anchor });
    season();
    return;
  }
  if (!list) {
    bindDays(view, { data: monthData, weather, meta, selected: anchor, href });
    return;
  }
  bindSessionEdits(view.querySelector("[data-sched-list]"), {
    skipped: () => {
      location.hash = `${href(anchor)}&changed=${Date.now()}`;
    },
  });
  // Today: today's day scrolls into view at once, also when the address already says today
  // (the link alone would change nothing then); the address follows without drawing the page
  // again. Outside the shown span the link opens the span with today.
  view.querySelector("[data-sched-today]")?.addEventListener("click", (event) => {
    if (!view.querySelector(`.sched-list-day[data-day="${today}"]`)) return;
    event.preventDefault();
    if (location.hash !== href(today)) history.replaceState(history.state, "", href(today));
    showListDay(view, today, { focus: true });
  });
  // On arrival the day in the address (today by default) is in view, unless it is the first
  // day anyway: then the header stays in view.
  if (anchor !== span.start) showListDay(view, anchor);
}

// The Day view (#466): a swipe moves a day; Today on today, or arriving through it, brings the
// line of the moment now into view.
function bindDay(view, { anchor, today, href, prev, next, query }) {
  const host = view.querySelector("[data-day-view]");
  if (host) bindDaySwipe(host, (step) => {
    location.hash = href(step > 0 ? next : prev);
  });
  const showNow = () => view.querySelector("[data-dv-now]")?.scrollIntoView({ block: "center", behavior: "instant" });
  view.querySelector("[data-sched-today]")?.addEventListener("click", (event) => {
    event.preventDefault();
    if (anchor === today) showNow();
    else location.hash = `${href(today)}&now=1`;
  });
  if (query.get("now") === "1") showNow();
}

// Today in the week view: this week's today scrolls into view and opens.
function bindWeekToday(view, { today, href, anchor }) {
  view.querySelector("[data-sched-today]")?.addEventListener("click", (event) => {
    const row = view.querySelector(`.wv-day[data-day="${today}"]`);
    if (!row) return;
    event.preventDefault();
    if (location.hash !== href(today)) history.replaceState(history.state, "", href(today));
    // The grid folds its days (open today's); the Overview's days are open blocks.
    const details = row.querySelector("details");
    if (details) details.open = true;
    row.scrollIntoView({ block: "start", behavior: "instant" });
    const head = row.querySelector(".wv-day-head");
    if (head) {
      head.tabIndex = -1;
      head.focus({ preventScroll: true });
    } else row.querySelector("summary")?.focus({ preventScroll: true });
  });
}

/** The month's grid with its week and day below it, in `host` (the chat, #1049). Returns what
 * its days show. */
export async function mountMonth(host, { date, today, meta, reload, uid }) {
  const { start, end } = rangeFor("month", date);
  const [data, weather] = await Promise.all([
    get("schedule", { start, end }).then((r) => r.data),
    get("weather").then((r) => r.data, () => null),
  ]);
  const title = monthYear(date, "long");
  host.innerHTML = `<h3 class="chat-part-title">${esc(title)}</h3>${gridHtml(data, { month: date.slice(0, 7), today, selected: date, title })}`;
  bindDays(host, { data, weather, meta, selected: date, reload, uid });
  return [data.days, data.events, data.races, weather?.days];
}

/** One day as the month's Overview shows it: its workouts fold open, in `host` (the chat). */
export async function mountDay(host, { date, today, meta, reload, uid }) {
  const [data, weather] = await Promise.all([
    get("schedule", { start: date, end: date }).then((r) => r.data),
    date >= today ? get("weather").then((r) => r.data, () => null) : null,
  ]);
  host.innerHTML = dayPanelHtml(data.days.find((d) => d.date === date), { data, weather, canEdit: !meta?.data?.share, uid });
  bindSessionEdits(host, { skipped: () => reload(date) });
  fillActivityWeather(host, date);
}
