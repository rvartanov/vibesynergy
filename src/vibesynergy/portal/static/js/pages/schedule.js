// Plan → Calendar (#247): a compact month or week grid, each session a bar in its sport's
// colour (solid when done, dashed when still planned) with its title where there is room
// (the week view: title, time and distance; the month view from 900px wide: a short title),
// and below it the day you pick: the weather, what you did and what is planned, with Move
// and Skip, and what was skipped, with Put back (session_edit.js). The day's measurements live on Today ("Open the day"). Without
// a view in the address a phone opens on the week, a wider screen on the month. A third view,
// Overview, lists the weeks of a year (renderOverview). The month and year in the header open
// a mini calendar to jump (date_picker.js). Arrow keys move the selected day
// (← → a day, ↑ ↓ a week); the day stays in the address so a reload keeps it. Weather comes
// from Garmin or Open-Meteo, not intervals.icu: per outdoor session at its start and hour,
// and a forecast for the coming days.
import { summarySpan, workoutLine } from "../accordion.js";
import { get } from "../api.js";
import { addDays, distanceUnit, esc, hoursMinutes, isNum, isoDay, longDate, metresPerUnit, monthYear, number, parseDay, shortDate, weekday, weekStartOf } from "../format.js";
import { N, t } from "../i18n.js";
import { sportIcon, sportKey, sportLabel } from "../symbols.js";
import { complianceChip } from "../compliance.js";
import { workoutHtml } from "../workout_text.js";
import { weatherHtml } from "../weather_day.js";
import { bindSessionEdits, sessionEditHtml, skippedHtml } from "../session_edit.js";
import { bindDatePicker, datePickerButtonHtml } from "../date_picker.js";
import { weekLine, weekName } from "../season_view.js";

const STATUS = {
  done: ["success", N("Done")],
  changed: ["advice", N("Changed")],
  missed: ["warning", N("Missed")],
  today: ["planned", N("Today")],
  upcoming: ["planned", N("Planned")],
};
const VIEWS = [
  ["month", N("Month")],
  ["week", N("Week")],
  ["overview", N("Overview")],
];
const MAX_BARS = 4;

// Training weeks (the summary, the season overview) run Monday to Sunday, as the server
// counts them; the calendar grid starts on the localisation's first weekday (#436).
function monday(day) {
  const back = (parseDay(day).getUTCDay() + 6) % 7;
  return addDays(day, -back);
}

function rangeFor(view, anchor) {
  if (view === "week") {
    const start = weekStartOf(anchor);
    return { start, end: addDays(start, 6) };
  }
  const first = `${anchor.slice(0, 7)}-01`;
  const d = parseDay(first);
  const last = isoDay(new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 0)));
  return { start: weekStartOf(first), end: addDays(weekStartOf(last), 6) };
}

function km(m) {
  return isNum(m) && m > 0 ? `${number(m / metresPerUnit(), 1)} ${distanceUnit()}` : "";
}

// One entry per session: planned sessions that were done count as done. Each has what the
// cell can write next to its bar: a title, the time and the distance.
function bars(day, races) {
  const out = races.filter((r) => r.date === day.date).map((r) => ({ state: "race", sport: "other", title: r.title || t("Race") }));
  for (const p of day.planned) {
    const state = p.status === "done" || p.status === "changed" ? "done" : p.status === "missed" ? "missed" : "planned";
    const did = (p.done || [])[0];
    out.push({ state, tentative: Boolean(p.tentative), sport: sportKey(p.sport), title: p.title || did?.name || sportLabel(p.sport), seconds: did?.moving_s ?? p.planned_s, distance: did?.distance_m ?? p.distance_m });
  }
  for (const d of day.done) out.push({ state: "done", sport: sportKey(d.sport), title: d.name || sportLabel(d.sport), seconds: d.moving_s, distance: d.distance_m });
  return out;
}

const STATE_WORD = { done: N("done"), planned: N("planned"), missed: N("missed"), race: N("race") };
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
  return `<span class="sched-item" data-sport="${esc(b.sport)}" data-state="${b.state}" title="${esc(tip)}"><span class="sched-bar" data-sport="${esc(b.sport)}" data-state="${b.state}"${mark}></span><span class="sched-title">${esc(b.title)}</span>${time || dist ? `<span class="sched-meta">${esc(time)}${time && dist ? `<span class="sched-dist"> · ${esc(dist)}</span>` : esc(dist)}</span>` : ""}</span>`;
}

function cellHtml(day, { today, month, selected, races }) {
  const items = bars(day, races);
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

function weekSummaryHtml(start, data) {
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
    ${week?.note ? `<details class="collapsible sched-note"><summary>${esc(t("Week note"))}</summary><div class="plan-note">${esc(week.note).replaceAll("\n", "<br>")}</div></details>` : ""}</section>`;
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

function dayPanelHtml(day, { data, weather, canEdit = false }) {
  if (!day) return "";
  // A race or event opens on Events, a date of a repeating event as that date (#424).
  const eventLink = (id, cls, text) => (id
    ? `<p><a class="${cls}" href="#/planning/events?edit=${encodeURIComponent(id)}" aria-label="${esc(t("Open {name} in Events", { name: text }))}">${esc(text)}</a></p>`
    : `<p><span class="${cls}">${esc(text)}</span></p>`);
  const races = [
    ...data.races.filter((r) => r.date === day.date).map((r) => eventLink(r.id, "chip race", r.priority ? `${r.priority} · ${r.title}` : r.title)),
    ...(data.events || []).filter((e) => e.date <= day.date && day.date < (e.end || addDays(e.date, 1))).map((e) => eventLink(e.id, "chip", e.title)),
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
  return `<section class="card sched-panel" aria-labelledby="sched-day-title" aria-live="polite">
    <div class="sched-panel-head"><h2 id="sched-day-title">${esc(longDate(day.date))}</h2>
      <a href="#/dashboard/${day.date}">${esc(t("Open the day"))}</a></div>
    ${day.date >= data.today ? weatherHtml((weather?.days || []).find((w) => w.date === day.date), weather?.location) : ""}
    ${races}
    ${done.length ? `<h3>${esc(t("Done"))}</h3><ul class="plain sched-list">${done.join("")}</ul>` : ""}
    ${planned.length ? `<h3>${esc(t("Planned"))}</h3><ul class="plain sched-list">${planned.join("")}</ul>` : ""}
    ${!done.length && !planned.length && !races ? `<p class="sub">${esc(t("Rest"))}</p>` : ""}
    ${skipped.length ? `<h3>${esc(t("Skipped"))}</h3><ul class="plain sched-list">${skipped.join("")}</ul>` : ""}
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
  const cells = data.days.map((d) => cellHtml(d, { today, month, selected, races: data.races })).join("");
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
    root.querySelector("[data-sched-week]").innerHTML = weekSummaryHtml(monday(date), data);
    root.querySelector("[data-sched-day]").innerHTML = dayPanelHtml(data.days.find((d) => d.date === date), { data, weather, canEdit: !meta?.data?.share });
    history.replaceState(null, "", href(date));
    fillActivityWeather(root, date);
  };
  if (!buttons.some((b) => b.dataset.day === selected)) selected = buttons[0]?.dataset.day;
  show(selected);
  const grid = root.querySelector(".sched-grid[role=group]");
  grid.addEventListener("click", (event) => {
    const button = event.target.closest(".sched-cell");
    if (button) show(button.dataset.day);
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

// The header of every view: back, the mini calendar (rule 41), forward, Today and the views.
function navHtml({ mode, anchor, prev, next, today, href, label }) {
  return `<nav class="sched-nav" aria-label="${esc(t("Calendar"))}">
      <a class="btn" href="${href(prev)}" aria-label="${esc(t(mode === "overview" ? "Previous year" : "Previous"))}">‹</a>
      ${datePickerButtonHtml(label, { mode: mode === "overview" ? "year" : mode })}
      <a class="btn" href="${href(next)}" aria-label="${esc(t(mode === "overview" ? "Next year" : "Next"))}">›</a>
      <a class="btn" href="${href(today)}" data-sched-today>${esc(t("Today"))}</a>
      <span class="sched-views">${VIEWS.map(([id, name]) => `<a class="btn" href="${href(anchor, id)}"${id === mode ? ' aria-current="page"' : ""}>${esc(t(name))}</a>`).join("")}</span>
    </nav>`;
}

// The day a pick in the mini calendar opens: today when it falls in the chosen month (or
// year), else the first day of it.
function pickedDay(day, today, span) {
  return today.slice(0, span) === day.slice(0, span) ? today : day;
}

export async function render(view, { query, meta, stale }) {
  const today = meta?.data?.today || isoDay(new Date());
  const phone = window.matchMedia("(max-width: 599px)").matches;
  const mode = VIEWS.some(([id]) => id === query.get("view")) ? query.get("view") : phone ? "week" : "month";
  const anchor = /^\d{4}-\d{2}-\d{2}$/.test(query.get("date") || "") ? query.get("date") : today;
  const href = (date, v = mode) => `#/schedule?view=${v}&date=${date}`;
  document.title = `${t("Calendar")} · ${t("Plan")} · VibeSynergy`;
  if (mode === "overview") return renderOverview(view, { meta, stale, today, anchor, href });
  const { start, end } = rangeFor(mode, anchor);
  const [{ data }, weather] = await Promise.all([
    get("schedule", { start, end }),
    get("weather").then((r) => r.data, () => null),
  ]);
  if (stale()) return;
  const month = mode === "month" ? anchor.slice(0, 7) : null;
  const a = parseDay(anchor);
  const prev = mode === "week" ? addDays(anchor, -7) : isoDay(new Date(Date.UTC(a.getUTCFullYear(), a.getUTCMonth() - 1, 1)));
  const next = mode === "week" ? addDays(anchor, 7) : isoDay(new Date(Date.UTC(a.getUTCFullYear(), a.getUTCMonth() + 1, 1)));
  const title = mode === "month" ? monthYear(anchor, "long") : t("Week of {date}", { date: longDate(start) });
  view.innerHTML = `<div class="page-head"><div><h1>${esc(t("Calendar"))}</h1><p class="sub">${esc(title)}</p></div></div>
    ${navHtml({ mode, anchor, prev, next, today, href, label: monthYear(anchor, "long") })}
    ${gridHtml(data, { mode, month, today, selected: anchor, title })}`;
  bindDatePicker(view.querySelector("[data-date-pick]"), {
    mode,
    value: anchor,
    today,
    onPick: (day) => {
      location.hash = href(mode === "month" ? pickedDay(day, today, 7) : day);
    },
  });
  bindDays(view, { data, weather, meta, mode, selected: anchor, href });
}

// Calendar → Overview (#247): the weeks of one year, each a row that opens like an accordion.
// A closed week says what the season list says of it (season_view.js: phase, kind, hours per
// sport, races and events); an open week shows what the week view shows: its days, the
// week's totals and the chosen day. One week open at a time; this week (or the week in the
// address) opens on arrival and scrolls into view. The mini calendar picks the year.
async function renderOverview(view, { meta, stale, today, anchor, href }) {
  const year = Number(anchor.slice(0, 4));
  const [season, weather] = await Promise.all([
    // A share link without the plan still shows the weeks, without their plan line.
    get("plan/season", { year, revisions: 1 }).then((r) => r.data, () => null),
    get("weather").then((r) => r.data, () => null),
  ]);
  if (stale()) return;
  const known = new Map((season?.weeks || []).map((w) => [w.monday, w]));
  const thisWeek = monday(today);
  const mondays = [];
  for (let m = monday(`${year}-01-01`); m <= `${year}-12-31`; m = addDays(m, 7)) mondays.push(m);
  const wanted = monday(anchor);
  const openWeek = mondays.includes(wanted) ? wanted : mondays.includes(thisWeek) ? thisWeek : mondays[0];
  const rows = mondays.map((m) => {
    const week = known.get(m) || { monday: m };
    const line = weekLine(week) || t("No plan for this week");
    const summary = [week.n != null ? shortDate(m) : "", m === thisWeek ? t("this week") : "", line].filter(Boolean).join(" · ");
    return `<details class="collapsible card sched-ov-week" name="sched-overview" data-week="${m}"${m === thisWeek ? ' aria-current="date"' : ""}${m === openWeek ? " open" : ""}>
      <summary><span class="sched-ov-name">${esc(weekName(week))}</span> ${summarySpan(summary)}</summary>
      <div class="sched-ov-body" data-week-body></div></details>`;
  }).join("");
  const label = String(year);
  view.innerHTML = `<div class="page-head"><div><h1>${esc(t("Calendar"))}</h1><p class="sub">${esc(t("Overview of {year}", { year }))}</p></div></div>
    ${navHtml({ mode: "overview", anchor, prev: pickedDay(`${year - 1}-01-01`, today, 4), next: pickedDay(`${year + 1}-01-01`, today, 4), today, href, label })}
    <div class="sched-overview">${rows}</div>`;
  bindDatePicker(view.querySelector("[data-date-pick]"), {
    mode: "year",
    value: anchor,
    today,
    onPick: (day) => {
      location.hash = href(pickedDay(day, today, 4));
    },
  });
  // An open week loads its days; a closed one lets them go, so the page holds one week's
  // panels (and their ids) at a time.
  const fill = async (details) => {
    if (details.dataset.loaded) return; // the toggle of a week drawn open comes later too
    details.dataset.loaded = "1";
    const body = details.querySelector("[data-week-body]");
    const start = details.dataset.week;
    body.innerHTML = `<p class="sub" role="status" aria-busy="true">${esc(t("Loading…"))}</p>`;
    let data;
    try {
      ({ data } = await get("schedule", { start, end: addDays(start, 6) }));
    } catch {
      body.innerHTML = `<p class="sub">${esc(t("This week could not be loaded."))}</p>`;
      delete details.dataset.loaded;
      return;
    }
    if (stale() || !details.open) return;
    const pick = [anchor, today].find((d) => d >= start && d <= addDays(start, 6)) || start;
    body.innerHTML = gridHtml(data, { mode: "week", month: null, today, selected: pick, title: weekName(known.get(start) || { monday: start }) });
    bindDays(body, { data, weather, meta, mode: "week", selected: pick, href });
  };
  // (app.js keeps one open and scrolls a week opened by hand into view.)
  view.querySelector(".sched-overview").addEventListener("toggle", (event) => {
    const details = event.target;
    if (!(details instanceof HTMLDetailsElement) || !details.matches(".sched-ov-week")) return;
    if (details.open) fill(details);
    else {
      delete details.dataset.loaded;
      details.querySelector("[data-week-body]").innerHTML = "";
    }
  }, true);
  // Today: in this year this week opens and scrolls into view at once, also when the address
  // already says today (the link alone would change nothing then); the address follows
  // without drawing the page again. In another year the link goes to this year.
  view.querySelector("[data-sched-today]")?.addEventListener("click", (event) => {
    const week = view.querySelector(`.sched-ov-week[data-week="${thisWeek}"]`);
    if (!week) return;
    event.preventDefault();
    if (location.hash !== href(today)) history.replaceState(history.state, "", href(today));
    week.open = true;
    week.scrollIntoView({ block: "start", behavior: "instant" });
    week.querySelector("summary")?.focus({ preventScroll: true });
  });
  const opened = view.querySelector(".sched-ov-week[open]");
  if (opened) {
    fill(opened);
    // At once, not smooth (rule 5); the html's scroll-padding keeps it clear of the header.
    opened.scrollIntoView({ block: "start", behavior: "instant" });
  }
}
