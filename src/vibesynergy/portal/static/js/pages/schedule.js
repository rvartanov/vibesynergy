// Plan → Calendar (#247, #424): a month or a week, each as a grid or as a list (Overview).
// The grid: each session a bar in its sport's colour (solid when done, dashed when still
// planned) with its title where there is room (the week view: title, time and distance; the
// month view from 900px wide: a short title), and below it the day you pick: the weather,
// what you did and what is planned, with Move and Skip, and what was skipped, with Put back
// (session_edit.js). The day's measurements live on Today ("Open the day"). Overview is the
// same span as a list (#424): Month + Overview is the month day by day, Week + Overview the
// week day by day, each day with what was done and planned; Today scrolls to today. The week
// view opens with the week's text from the plan (its title, focus, targets and note; it was
// the Week tab, #424) and, for this week, whether the workouts are on your watch. The
// calendar remembers the last view on this device; without one a phone opens on the week, a
// wider screen on the month. The month and year in the header open a mini calendar to jump
// (date_picker.js). Arrow keys move the selected day (← → a day, ↑ ↓ a week); the day stays
// in the address so a reload keeps it. Weather comes from Garmin or Open-Meteo, not
// intervals.icu: per outdoor session at its start and hour, and a forecast for the coming days.
// Calendar items and races (#424 phase b) show as bars in their kind's colour (a note is an
// outlined bar with a note icon); "+" (bottom right), "+ Add" in a day, or a tap on the
// chosen day again opens a new item sheet on that day (calendar_item.js); a tap on an item
// in the day opens its sheet.
import { summarySpan, workoutLine } from "../accordion.js";
import { get } from "../api.js";
import { addDays, distanceUnit, esc, hoursMinutes, isNum, isoDay, longDate, metresPerUnit, monthYear, number, parseDay, weekday, weekStartOf } from "../format.js";
import { N, t } from "../i18n.js";
import { sportIcon, sportKey, sportLabel } from "../symbols.js";
import { complianceChip } from "../compliance.js";
import { workoutHtml } from "../workout_text.js";
import { weatherHtml } from "../weather_day.js";
import { bindSessionEdits, sessionEditHtml, skippedHtml } from "../session_edit.js";
import { bindDatePicker, datePickerButtonHtml } from "../date_picker.js";
import { bindAskSteps } from "../garmin_watch.js";
import { groupWaitingHtml } from "../group_training.js";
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
// Two choices: the span (a month or a week) and how it shows (a grid, or a list: Overview).
const SPANS = [
  ["month", N("Month")],
  ["week", N("Week")],
];
const LAYOUTS = [
  ["grid", N("Grid")],
  ["list", N("Overview")],
];
const WEEK_KINDS = {
  load: N("Load week"),
  recovery: N("Recovery week"),
  race: N("Race week"),
  taper: N("Taper week"),
};
// The last view (span and layout), kept on this device (#424).
const KEEP = "vibesynergy-calendar-view";
const MAX_BARS = 4;

// Training weeks (the summary, the season overview) run Monday to Sunday, as the server
// counts them; the calendar grid starts on the localisation's first weekday (#436).
function monday(day) {
  const back = (parseDay(day).getUTCDay() + 6) % 7;
  return addDays(day, -back);
}

// The first and last day of the month of `day`.
function monthOf(day) {
  const first = `${day.slice(0, 7)}-01`;
  const d = parseDay(first);
  return { start: first, end: isoDay(new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 0))) };
}

function rangeFor(view, anchor) {
  if (view === "week") {
    const start = weekStartOf(anchor);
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
function bars(day, races, events = []) {
  // A race or item with a sport shows its icon before the title (#424 sport addendum).
  const out = races.filter((r) => r.date === day.date).map((r) => ({ state: "race", sport: "other", icon: r.sport, title: r.title || t("Race") }));
  // Calendar items (#424 phase b): a bar in their kind's colour; a note is quieter (outlined,
  // with a note icon) because it does nothing to load or plan.
  for (const e of eventsOn(day, { events })) out.push({ state: "event", kind: e.kind || "other", sport: "other", icon: e.sport, title: e.title });
  for (const p of day.planned) {
    const state = p.status === "done" || p.status === "changed" ? "done" : p.status === "missed" ? "missed" : "planned";
    const did = (p.done || [])[0];
    out.push({ state, tentative: Boolean(p.tentative), sport: sportKey(p.sport), title: p.title || did?.name || sportLabel(p.sport), seconds: did?.moving_s ?? p.planned_s, distance: did?.distance_m ?? p.distance_m });
  }
  for (const d of day.done) out.push({ state: "done", sport: sportKey(d.sport), title: d.name || sportLabel(d.sport), seconds: d.moving_s, distance: d.distance_m });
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
  const tip = [b.title, time, dist, t(b.tentative ? TENTATIVE : STATE_WORD[b.state])].filter(Boolean).join(" · ");
  const mark = b.tentative ? " data-tentative" : "";
  const kind = b.kind ? ` data-kind="${esc(b.kind)}"` : "";
  const icon = b.kind === "other" ? NOTE_ICON : sportIconHtml(b.icon);
  return `<span class="sched-item" data-sport="${esc(b.sport)}" data-state="${b.state}"${kind} title="${esc(tip)}"><span class="sched-bar" data-sport="${esc(b.sport)}" data-state="${b.state}"${kind}${mark}></span><span class="sched-title">${icon}${esc(b.title)}</span>${time || dist ? `<span class="sched-meta">${esc(time)}${time && dist ? `<span class="sched-dist"> · ${esc(dist)}</span>` : esc(dist)}</span>` : ""}</span>`;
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
    ...items.map((b) => b.title),
  ].filter(Boolean).join(", ");
  const cls = ["sched-cell", day.date === today ? "is-today" : "", outside ? "is-outside" : ""].filter(Boolean).join(" ");
  return `<button type="button" class="${cls}" data-day="${day.date}" aria-pressed="${day.date === selected}" aria-label="${esc(label)}" tabindex="${day.date === selected ? 0 : -1}"${day.date === today ? ' aria-current="date"' : ""}>
    <span class="sched-num"><span class="sched-wd">${esc(weekday(day.date))} </span>${esc(String(Number(day.date.slice(8))))}</span>
    <span class="sched-bars">${shown}${more}</span></button>`;
}

// The week's totals below the grid. The week view has the week note on top already.
function weekSummaryHtml(start, data, { note = true } = {}) {
  const s = data.week_summary?.[start];
  const week = data.weeks.find((w) => w.start === start);
  const days = data.days.filter((d) => d.date >= start && d.date <= addDays(start, 6));
  const target = (week?.targets || []).reduce((sum, x) => sum + (isNum(x.time_s) ? x.time_s : 0), 0);
  const planned = days.flatMap((d) => d.planned).reduce((sum, p) => sum + (isNum(p.planned_s) ? p.planned_s : 0), 0);
  const goal = target || planned;
  const facts = [
    [t("Time"), hoursMinutes(s?.time_s || 0) + (goal ? ` / ${hoursMinutes(goal)}` : "")],
    // Unknown load (no power, pace or heart rate to count it from) is a dash, never a zero.
    [t("Load"), isNum(s?.load) ? number(s.load) : "—"],
    [t("Activities"), number(s?.count || 0)],
  ];
  // Per discipline: done, and what is planned or the week's target.
  const plan = data.week_planned?.[start] || {};
  const families = [...new Set([...Object.keys(s?.sports || {}), ...Object.keys(plan)])];
  const sports = families.map((fam) => {
    const x = (s?.sports || {})[fam] || { time_s: 0, distance_m: 0 };
    const p = plan[fam];
    const goal = p ? (isNum(p.target_s) ? p.target_s : p.time_s) : 0;
    const time = hoursMinutes(x.time_s) + (goal ? ` / ${hoursMinutes(goal)}` : "");
    const distText = p?.distance_m
      ? t("{done} of {planned} planned", { done: km(x.distance_m || 0), planned: km(p.distance_m) })
      : x.distance_m ? km(x.distance_m) : "";
    return `<li data-sport="${esc(sportKey(fam))}"><span class="sport-icon">${sportIcon(sportKey(fam))}</span>${esc(sportLabel(fam))} ${esc(time)}${distText ? ` · ${esc(distText)}` : ""}</li>`;
  }).join("");
  return `<section class="card sched-summary" aria-labelledby="sched-week-title">
    <h2 id="sched-week-title">${esc(week?.title || t("Week of {date}", { date: longDate(start) }))}</h2>
    <dl class="sched-facts">${facts.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>
    ${sports ? `<ul class="plain sched-sports">${sports}</ul>` : ""}
    ${note && week?.note ? `<details class="collapsible sched-note"><summary>${esc(t("Week note"))}</summary><div class="plan-note">${esc(week.note).replaceAll("\n", "<br>")}</div></details>` : ""}</section>`;
}

function statsLine(x) {
  return [isNum(x.moving_s) ? hoursMinutes(x.moving_s) : "", km(x.distance_m), isNum(x.load) ? t("load {n}", { n: number(x.load) }) : "", isNum(x.avg_hr) ? `${number(x.avg_hr)} bpm` : ""].filter(Boolean).join(" · ");
}

function doneCard(x, plan = null) {
  const line = statsLine(x);
  const planned = plan ? `<div class="sub">${esc(t("Planned: {title}", { title: plan.title || "" }))} ${complianceChip(x.compliance, x.compliance_source)}${plan.status === "changed" ? ` <span class="chip advice">${esc(t("Changed"))}</span>` : ""}</div>` : "";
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

function plannedCard(p, edit = null) {
  const [tone, label] = p.tentative ? ["planned", TENTATIVE] : STATUS[p.status] || ["", ""];
  const facts = [isNum(p.planned_s) ? hoursMinutes(p.planned_s) : "", km(p.distance_m)].filter(Boolean).join(" · ");
  const details = p.description ? `<details class="collapsible sched-details" name="sched-workouts"><summary>${esc(t("Workout details"))} ${summarySpan(workoutLine(p.description))}</summary>${workoutHtml(p.description)}</details>` : "";
  return `<li class="sched-entry is-planned" data-sport="${esc(sportKey(p.sport))}"><span class="sport-icon">${sportIcon(sportKey(p.sport))}</span>
    <div><b>${esc(p.title || "")}</b>${label ? ` <span class="chip ${tone}">${esc(t(label))}</span>` : ""}${facts ? `<div class="sub">${esc(facts)}</div>` : ""}${details}${edit || ""}</div></li>`;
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

function dayBodyHtml(day, { data, canEdit = false }) {
  // A race or calendar item opens its sheet (#424 phase b), a date of a repeating one as
  // that date; a note looks quieter, an item from RunSynergy says so.
  const eventLink = (id, cls, text, { kind = "", from = false, sport = "" } = {}) => {
    const icon = kind === "other" ? NOTE_ICON : sportIconHtml(sport);
    const source = from ? ` <span class="sub">${esc(t("From RunSynergy"))}</span>` : "";
    const data = kind ? ` data-kind="${esc(kind)}"` : "";
    return id && canEdit
      ? `<p><button class="${cls} item-open" type="button" data-item-open="${esc(id)}"${data} aria-label="${esc(t("Open {name}", { name: text }))}">${icon}${esc(text)}</button>${source}</p>`
      : `<p><span class="${cls}"${data}>${icon}${esc(text)}</span>${source}</p>`;
  };
  const races = [
    ...racesOn(day, data).map((r) => eventLink(r.id, "chip race", r.priority ? `${r.priority} · ${r.title}` : r.title, { sport: r.sport })),
    ...eventsOn(day, data).map((e) => eventLink(e.id, "chip cal-item", [e.start_time, e.title].filter(Boolean).join(" "), { kind: e.kind || "other", from: e.runsynergy, sport: e.sport })),
  ].join("");
  // A planned session that was done shows once: the activity, with what was planned.
  // A multisport is one holder with its parts inside; a part keeps what was planned.
  const entries = [...day.planned.flatMap((p) => (p.done || []).map((d) => ({ d: { ...d, sport: d.sport || p.sport }, p }))), ...day.done.map((d) => ({ d, p: null }))];
  const holders = day.multisport || [];
  const inHolder = new Set(holders.flatMap((h) => h.parts));
  const partCard = new Map(entries.filter(({ d }) => inHolder.has(d.id)).map(({ d, p }) => [d.id, doneCard(d, p)]));
  const done = [
    ...holders.map((h) => multisportCard(h, h.parts.map((id) => partCard.get(id) || "").join(""))),
    ...entries.filter(({ d }) => !inHolder.has(d.id)).map(({ d, p }) => doneCard(d, p)),
  ];
  const editable = (p) => canEdit && data.editable && p.session_id && day.date >= data.today && p.status !== "done";
  // A planned brick is one holder with its ride and run, while neither is done yet.
  const brickParts = new Set();
  const brickCards = (day.planned_multisport || []).filter((b) => b.parts.every((i) => !(day.planned[i].done || []).length)).map((b) => {
    b.parts.forEach((i) => brickParts.add(i));
    const inner = b.parts.map((i) => plannedCard(day.planned[i], editable(day.planned[i]) ? sessionEditHtml(day.planned[i].session_id, day.date, data.today) : null)).join("");
    return `<li class="sched-entry is-planned is-multisport" data-sport="brick"><span class="sport-icon">${sportIcon("brick")}</span>
      <div><details class="collapsible sched-multi" open><summary><b>${esc(b.title)}</b> <span class="sub">${esc(t("Multisport"))} · ${esc(hoursMinutes(b.planned_s))}</span></summary>
        <ul class="plain sched-list sched-parts">${inner}</ul></details></div></li>`;
  });
  const planned = [...brickCards, ...day.planned.filter((p, i) => !brickParts.has(i) && !(p.done || []).length).map((p) => plannedCard(p, editable(p) ? sessionEditHtml(p.session_id, day.date, data.today) : null))];
  // A skipped session, with Put back or why it cannot be put back (#330).
  const skipped = canEdit && data.editable ? (day.skipped || []).map((s) => skippedHtml(s)) : [];
  return `${races}
    ${done.length ? `<h3>${esc(t("Done"))}</h3><ul class="plain sched-list">${done.join("")}</ul>` : ""}
    ${planned.length ? `<h3>${esc(t("Planned"))}</h3><ul class="plain sched-list">${planned.join("")}</ul>` : ""}
    ${!done.length && !planned.length && !races ? `<p class="sub">${esc(t("Rest"))}</p>` : ""}
    ${skipped.length ? `<h3>${esc(t("Skipped"))}</h3><ul class="plain sched-list">${skipped.join("")}</ul>` : ""}
    ${canEdit ? `<p class="actions"><button class="btn small" type="button" data-item-new="${day.date}" aria-label="${esc(t("Add to {date}", { date: longDate(day.date) }))}">${esc(t("+ Add"))}</button></p>` : ""}`;
}

function dayPanelHtml(day, { data, weather, canEdit = false }) {
  if (!day) return "";
  return `<section class="card sched-panel" aria-labelledby="sched-day-title" aria-live="polite">
    <div class="sched-panel-head"><h2 id="sched-day-title">${esc(longDate(day.date))}</h2>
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

// The grid of days (a month, or one week) with its weekday head and legend.
function gridHtml(data, { mode, month, today, selected, title }) {
  const week = mode === "month" ? "" : " is-week";
  const cells = data.days.map((d) => cellHtml(d, { today, month, selected, races: data.races, events: data.events })).join("");
  return `<div class="sched-grid-wrap">
      <div class="sched-grid sched-head${week}" aria-hidden="true">${data.days.slice(0, 7).map((d) => `<span>${esc(weekday(d.date))}</span>`).join("")}</div>
      <div class="sched-grid${week}" role="group" aria-label="${esc(title)}">${cells}</div>
      <p class="sub sched-legend"><span class="sched-bar" data-state="done" data-sport="run"></span> ${esc(t("done"))} <span class="sched-bar" data-state="planned" data-sport="run"></span> ${esc(t("planned"))} <span class="sched-bar" data-state="missed" data-sport="run"></span> ${esc(t("missed"))}${data.days.some((d) => d.planned.some((p) => p.tentative)) ? ` <span class="sched-bar" data-state="planned" data-sport="run" data-tentative></span> ${esc(t(TENTATIVE))}` : ""}</p>
    </div>
    <div data-sched-week></div>
    <div data-sched-day></div>`;
}

// The days of `root`'s grid: tap or arrow to a day, and the week's totals and the day's panel
// show below it. The day goes into the address (`href(day)`) so a reload keeps it.
function bindDays(root, { data, weather, meta, mode, selected, href }) {
  const buttons = [...root.querySelectorAll(".sched-cell")];
  const show = (date, { focus = false } = {}) => {
    selected = date;
    for (const b of buttons) {
      const on = b.dataset.day === date;
      b.setAttribute("aria-pressed", String(on));
      b.tabIndex = on ? 0 : -1;
      if (on && focus) b.focus();
    }
    root.querySelector("[data-sched-week]").innerHTML = weekSummaryHtml(monday(date), data, { note: mode === "month" });
    root.querySelector("[data-sched-day]").innerHTML = dayPanelHtml(data.days.find((d) => d.date === date), { data, weather, canEdit: !meta?.data?.share });
    history.replaceState(null, "", href(date));
    fillActivityWeather(root, date);
  };
  if (!buttons.some((b) => b.dataset.day === selected)) selected = buttons[0]?.dataset.day;
  show(selected);
  const grid = root.querySelector(".sched-grid[role=group]");
  grid.addEventListener("click", (event) => {
    const button = event.target.closest(".sched-cell");
    if (!button) return;
    // A tap on the chosen day again opens a new item on it (#424 phase b).
    if (button.dataset.day === selected && !meta?.data?.share) openSheet({ date: selected, opener: button });
    else show(button.dataset.day);
  });
  bindSessionEdits(root.querySelector("[data-sched-day]"), {
    skipped: () => {
      location.hash = `${href(selected)}&changed=${Date.now()}`;
    },
  });
  grid.addEventListener("keydown", (event) => {
    // The week is a list of days on a narrow screen: up and down then move one day.
    const column = mode !== "month" && window.matchMedia("(max-width: 899px)").matches;
    const move = { ArrowRight: 1, ArrowLeft: -1, ArrowDown: column ? 1 : 7, ArrowUp: column ? -1 : -7 }[event.key];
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
      <a class="btn" href="${href(prev)}" aria-label="${esc(t("Previous"))}">‹</a>
      ${datePickerButtonHtml(label, { mode })}
      <a class="btn" href="${href(next)}" aria-label="${esc(t("Next"))}">›</a>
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

// The week's text from the plan (#424; it was the Week tab), as one closed bar: on top of
// the week view, and at the start of every week in the month's Overview. The summary says it
// first in a few words: the phase and kind (or the focus), and the hours and distance
// planned. Inside: the week's name, the focus, the targets per sport and the full note. Every
// bar is in one group (`name`), so one is open at a time. On the week view nothing when the
// plan says nothing about the week; in the Overview every week has its bar (`always`).
function weekBarHtml(start, data, planWeek, { always = false } = {}) {
  const week = data.weeks.find((w) => w.start === start);
  const note = (week?.note || "").trim();
  const [focus, ...more] = note ? note.split(/\n\s*\n/) : [];
  const targets = (week?.targets || []).filter((x) => isNum(x.time_s) && x.time_s > 0);
  if (!always && !week?.title && !note && !targets.length && !planWeek) return "";
  // The plan's week title holds its number, phase and kind; read, they are said in words.
  const name = isNum(planWeek?.number) ? t("Week {n}", { n: number(planWeek.number) }) : "";
  const title = (planWeek ? name : week?.title) || t("Week of {date}", { date: longDate(start) });
  const meta = [planWeek?.phase, planWeek?.kind && WEEK_KINDS[planWeek.kind] ? t(WEEK_KINDS[planWeek.kind]) : ""].filter(Boolean).join(" · ");
  const planned = Object.values(data.week_planned?.[start] || {});
  // The hours planned: the week's targets, else its sessions, else the plan's own label.
  const time = targets.reduce((sum, x) => sum + x.time_s, 0)
    || planned.reduce((sum, p) => sum + (isNum(p.target_s) ? p.target_s : isNum(p.time_s) ? p.time_s : 0), 0);
  const distance = planned.reduce((sum, p) => sum + (isNum(p.distance_m) ? p.distance_m : 0), 0);
  const amount = [time ? hoursMinutes(time) : planWeek?.hours_label || "", km(distance)].filter(Boolean).join(" · ");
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

// The list (Overview, #424): every day of the span below each other, each with what it holds.
function listHtml(data, { start, end, today, canEdit, title, planWeeks = null }) {
  const days = data.days.filter((d) => d.date >= start && d.date <= end).map((day) => {
    const current = day.date === today ? ' aria-current="date"' : "";
    const rest = isRest(day, data);
    // The month's Overview: the week's bar where each week starts (and on the first day).
    const first = monday(day.date);
    const bar = planWeeks && (day.date === first || day.date === start) ? weekBarHtml(first, data, planWeeks.find((w) => w.start === first), { always: true }) : "";
    return `${bar ? `<li class="sched-list-week">${bar}</li>` : ""}<li class="card sched-list-day${day.date === today ? " is-today" : ""}${rest ? " is-rest" : ""}" data-day="${day.date}"${current}>
      <h2 class="sched-list-date" tabindex="-1"><a href="#/dashboard/${day.date}">${esc(longDate(day.date))}</a>${day.date === today ? ` <span class="chip planned">${esc(t("Today"))}</span>` : ""}</h2>
      ${dayBodyHtml(day, { data, canEdit })}</li>`;
  }).join("");
  return `<ol class="plain sched-day-list" aria-label="${esc(title)}" data-sched-list>${days}</ol>`;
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
  const today = meta?.data?.today || isoDay(new Date());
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
  const thisWeek = week && grid.start <= today && today <= grid.end;
  const [{ data }, weather, planning] = await Promise.all([
    get("schedule", span),
    get("weather").then((r) => r.data, () => null),
    // The week view's plan facts: the week's number, phase and kind, and for this week the
    // watch check and the group trainings waiting for you. A link without the plan: none.
    week || list ? get("planning", { week: monday(anchor) }).then((r) => r.data, () => null) : Promise.resolve(null),
  ]);
  if (stale()) return;
  const month = mode === "month" ? anchor.slice(0, 7) : null;
  const a = parseDay(anchor);
  const prev = week ? addDays(anchor, -7) : isoDay(new Date(Date.UTC(a.getUTCFullYear(), a.getUTCMonth() - 1, 1)));
  const next = week ? addDays(anchor, 7) : isoDay(new Date(Date.UTC(a.getUTCFullYear(), a.getUTCMonth() + 1, 1)));
  const title = mode === "month" ? monthYear(anchor, "long") : t("Week of {date}", { date: longDate(grid.start) });
  const planWeek = (planning?.plan?.weeks || []).find((w) => w.start === monday(anchor));
  const waiting = share || !thisWeek ? [] : (planning?.group_trainings || []).filter((g) => g.state === "proposed");
  const top = week
    ? `${weekBarHtml(monday(anchor), data, planWeek)}
      ${waiting.length ? groupWaitingHtml(waiting) : ""}`
    : "";
  view.innerHTML = `<div class="page-head"><div><h1>${esc(t("Calendar"))}</h1><p class="sub">${esc(title)}${list ? ` · ${esc(t("Overview"))}` : ""}</p></div></div>
    ${navHtml({ mode, list, anchor, prev, next, today, href, label: monthYear(anchor, "long") })}
    ${top}
    <p class="sub" data-item-notice role="status" aria-live="polite"></p>
    ${list ? listHtml(data, { ...span, today, canEdit: !share, title, planWeeks: mode === "month" ? planning?.plan?.weeks || [] : null }) : gridHtml(data, { mode, month, today, selected: anchor, title })}
    ${share ? "" : `<button class="item-fab" type="button" data-item-fab aria-label="${esc(t("New calendar item"))}"><span aria-hidden="true">+</span></button>`}`;
  mountNotice(view.querySelector("[data-item-notice]"), { reload: reloadCalendar });
  if (!share) offerKeptItem(view, { done: reloadCalendar, before: view.querySelector("[data-item-notice]") });
  view.dataset.itemDay = anchor;
  if (!share && !view.dataset.itemBound) {
    // The view stays between draws: bound once, the day from the latest draw or address.
    view.dataset.itemBound = "1";
    view.addEventListener("click", (event) => {
      const button = event.target.closest("[data-item-open], [data-item-new], [data-item-fab]");
      if (!button || !location.hash.startsWith("#/schedule")) return;
      const day = button.dataset.itemNew || new URLSearchParams(location.hash.split("?")[1] || "").get("date") || view.dataset.itemDay;
      if (button.dataset.itemOpen) openSheet({ id: button.dataset.itemOpen, opener: button });
      else openSheet({ date: day, opener: button });
    });
  }
  bindDatePicker(view.querySelector("[data-date-pick]"), {
    mode,
    value: anchor,
    today,
    onPick: (day) => {
      location.hash = href(mode === "month" ? pickedDay(day, today, 7) : day);
    },
  });
  bindAskSteps(view);
  if (!list) {
    bindDays(view, { data, weather, meta, mode, selected: anchor, href });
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
