// The season chart (#1191): the plan in weeks, the one component wherever the app shows a
// season (the preview of a new or changed plan, Training → Form, the calendar's week view, the
// Ahead tile). Per week a bar with a part per sport: filled is done, light with an edge is still
// planned, and an open outline is the plan (or, in a preview, the plan as it is now). Under the
// bars what each week is: a race, recovery or taper with its icon, and the phase as a band.
// Load, time or distance; with a loader also the fitness line. One sentence above says what it
// shows; the same numbers are in a table; a week opens its overview with its workouts.
//
// It works with the data it is given (season_data.js has the shape) and never asks a server:
// a page without an account can use it. `seasonChartHtml` gives the HTML and one listener on
// the document does the rest, so a page only puts the string in place.
//
// Keyboard: the bars are one slider (← → a week, Page Up/Down four, Home, End) that says each
// week as a sentence; the same steps are buttons. Colour is never the only sign: filled, light
// and outline differ in shape, the parts stand in the order of the legend, and the overview and
// the table name every number.
import { esc, hoursMinutes, isNum, km, monthName, number, shortDate, shortDay, addDays } from "./format.js";
import { N, t } from "./i18n.js";
import { iconSvg } from "./ds_icons.js";
import { messageIcon, sportIcon, sportKey } from "./symbols.js";
import { once, phaseText } from "./plan_phase.js";
import { TWICE_LABEL, calIcon, keyIcon } from "./calendar_icons.js";
import { COACHING, METRICS, WEEK_KINDS, allUnknown, amount, anyKnown, currentIndex, familiesIn, familyLabel, figure, firstMetric, hardDays, isEstimate, longest, metricLabel, missing, missingText, phaseRuns, scale, sentence, total, valueOf, wasOf, weekKind, weekName } from "./season_data.js";

const KEEP = "vibesynergy-season-metric";
const TAPER = '<svg class="ds-i" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="M16 17h6v-6"/><path d="m22 17-8.5-8.5-5 5L2 7"/></svg>';
// The end of a plan without a race: nothing follows it by itself.
const ENDS = '<svg class="ds-i" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="M17 12H3"/><path d="m11 18 6-6-6-6"/><path d="M21 5v14"/></svg>';
// How a workout went, as a quiet icon with its name; the overview names the ones it uses.
const STATUS = { done: ["done", N("Done")], changed: ["changed", N("Changed")], missed: ["missed", N("Missed")], optional: ["optional", N("Optional")], extra: ["extra", N("Not in the plan")], [COACHING]: ["coaching_session", N("Coaching")] };
const statusOf = (x) => STATUS[x.status] || (x.optional ? STATUS.optional : null);

// Every drawn chart by its id: the data, the options and what is chosen now.
const drawn = new Map();
let nextId = 1;

function kept() {
  try {
    return localStorage.getItem(KEEP) || "";
  } catch {
    return "";
  }
}

function keep(metric) {
  try {
    localStorage.setItem(KEEP, metric);
  } catch {
    // private window: it applies to this page only
  }
}

const pct = (v, max) => `${Math.max(0, Math.min(100, ((v || 0) / max) * 100)).toFixed(2)}%`;
const familyIcon = (f) => (f === COACHING ? calIcon("coaching_session", "", { hidden: true }) : `<span class="sport-icon" aria-hidden="true">${sportIcon(sportKey(f), 14)}</span>`);
const colour = (f) => (f === COACHING ? COACHING : sportKey(f));

// Drawing -------------------------------------------------------------------------------

function stackHtml(side, families, metric, max, cls) {
  const parts = families.map((f) => [f, valueOf(side, f, metric)]).filter(([, v]) => v);
  if (!parts.length) return "";
  // Bottom to top: the first sport stands on the axis (column-reverse).
  return `<span class="sc-stack ${cls}">${parts.map(([f, v]) => `<i data-sport="${colour(f)}"${isEstimate(side, metric, f) ? ' class="is-estimate"' : ""} style="height:${pct(v, max)}"></i>`).join("")}</span>`;
}

// A week that began shows what was done with the plan as an outline; until something is done,
// this week stands there as the plan it still is.
const began = (s, w) => w.start < s.data.weeks[s.now]?.start || (w.start <= s.data.today && Object.keys(w.done).length > 0) || (s.now < 0 && w.start <= s.data.today);

function columnHtml(s, w, i, families, max) {
  const compare = s.opts.view === "compare";
  const now = i === s.now;
  const over = began(s, w) && !compare;
  const outline = compare ? (w.was || !s.fresh ? total(wasOf(w).planned, s.metric) : null) : over ? total(w.planned, s.metric) : null;
  const unknown = missing(w.planned, s.metric) + missing(w.done, s.metric);
  const bars = over ? stackHtml(w.done, families, s.metric, max, "is-done") : stackHtml(w.planned, families, s.metric, max, "is-plan");
  const height = Math.max(total(w.planned, s.metric) || 0, over ? (total(w.done, s.metric) || 0) + (valueOf(w.done, COACHING, s.metric) || 0) : 0);
  return `<span class="sc-w${now ? " is-now" : ""}${i === s.pick ? " is-picked" : ""}" data-sc-week="${i}">${bars}${isNum(outline) ? `<span class="sc-outline${isEstimate(compare ? wasOf(w).planned : w.planned, s.metric) ? " is-estimate" : ""}" style="height:${pct(outline, max)}"></span>` : ""}${unknown ? `<span class="sc-unknown" style="bottom:${pct(height, max)}"></span>` : ""}</span>`;
}

const raceMark = (race) => `${messageIcon("race", 12)}${/^[ABC]$/.test(race.priority || "") ? `<b>${race.priority}</b>` : ""}`;

// On a narrow chart a run of recovery or taper weeks has one mark, at its start.
function markHtml(w, i, weeks) {
  const race = w.races[0];
  const again = weeks[i - 1]?.kind === w.kind && !weeks[i - 1].races.length ? " is-again" : "";
  if (race) return `<span class="sc-mark is-race">${raceMark(race)}</span>`;
  if (w.kind === "race") return `<span class="sc-mark is-race">${messageIcon("race", 12)}</span>`;
  if (w.ends) return `<span class="sc-mark is-race">${ENDS}</span>`;
  if (w.kind === "recovery") return `<span class="sc-mark is-recovery${again}">${messageIcon("recovery", 12)}</span>`;
  if (w.kind === "taper") return `<span class="sc-mark is-taper${again}">${TAPER}</span>`;
  return "<span></span>";
}

// Months under the bars: at most about a dozen names, half of them on a narrow chart.
function monthsHtml(weeks) {
  const starts = weeks.map((w, i) => [w.start, i]).filter(([d], i) => i === 0 || d.slice(0, 7) !== weeks[i - 1].start.slice(0, 7));
  if (starts.length > 2 && starts[1][1] < 2) starts.shift();
  const step = Math.max(1, Math.ceil(starts.length / 12));
  const small = Math.max(1, Math.ceil(starts.length / 6));
  return starts.filter((_, i) => i % step === 0).map(([d, i], k) => {
    const january = d.startsWith("-01", 4);
    const end = (weeks.length - i) / weeks.length < 0.1; // no room to its right
    return `<span class="${(k * step) % small ? "is-minor" : ""}${end ? " is-end" : ""}" style="grid-column:${i + 1}">${esc(january && weeks.length > 12 ? d.slice(0, 4) : monthName(d, "short"))}</span>`;
  }).join("");
}

function fitnessHtml(s) {
  const points = s.data.weeks.map((w, i) => [i, w.fitness]).filter(([, f]) => isNum(f?.value));
  if (points.length < 2) return `<p class="sub">${esc(t("No fitness is known for these weeks."))}</p>`;
  const values = points.map(([, f]) => f.value);
  const low = Math.min(...values);
  const span = Math.max(...values) - low || 1;
  const n = s.data.weeks.length;
  const at = ([i, f]) => `${(i + 0.5).toFixed(1)},${(36 - ((f.value - low) / span) * 32).toFixed(1)}`;
  const seen = points.filter(([, f]) => !f.projected);
  const ahead = [...seen.slice(-1), ...points.filter(([, f]) => f.projected)];
  const line = (list, cls) => (list.length > 1 ? `<polyline class="${cls}" points="${list.map(at).join(" ")}" vector-effect="non-scaling-stroke"/>` : "");
  const from = points[0][1].value;
  const to = points.at(-1)[1].value;
  const text = ahead.length > 1
    ? t("Fitness at the end of each week: from {from} to {to}; the dashed part is the projection.", { from: number(from), to: number(to) })
    : t("Fitness at the end of each week: from {from} to {to}.", { from: number(from), to: number(to) });
  return `<div class="sc-row sc-fitness"><span class="sc-side" aria-hidden="true"><span>${number(Math.max(...values))}</span><span>${number(low)}</span></span>
    <svg viewBox="0 0 ${n} 40" preserveAspectRatio="none" aria-hidden="true" focusable="false">${line(seen, "is-seen")}${line(ahead, "is-ahead")}</svg></div>
    <p class="sub">${esc(text)}</p>`;
}

function plotHtml(s) {
  const { weeks } = s.data;
  const families = familiesIn(s.data);
  const { max, ticks } = scale(s.data, s.metric);
  const here = s.pick >= 0 ? s.pick : Math.max(s.now, 0);
  const phases = phaseRuns(weeks);
  const today = s.now >= 0 ? `<span class="sc-today${s.now + 1 > weeks.length * 0.9 ? " is-end" : ""}" style="left:${pct(s.now + 0.5, weeks.length)}"><span>${esc(t("Today"))}</span></span>` : "";
  return `<div class="sc-scroll"><div class="sc-grid" style="--weeks:${weeks.length}">
    <div class="sc-row sc-top" aria-hidden="true"><span class="sc-side">${esc(s.metric === "load" ? "" : s.metric === "hours" ? t("h") : unitOf())}</span><span class="sc-over">${today}</span></div>
    <div class="sc-row"><span class="sc-side" aria-hidden="true">${ticks.map((v) => `<span style="bottom:${pct(v, max)}">${esc(tick(s.metric, v))}</span>`).join("")}</span>
      <div class="sc-plot" role="slider" tabindex="0" data-sc-plot aria-label="${esc(t("Weeks: {metric}", { metric: metricLabel(s.metric) }))}" aria-valuemin="1" aria-valuemax="${weeks.length}" aria-valuenow="${here + 1}" aria-valuetext="${esc(weekSentence(s, here))}">
        ${ticks.map((v) => `<span class="sc-line" style="bottom:${pct(v, max)}"></span>`).join("")}
        ${weeks.map((w, i) => columnHtml(s, w, i, families, max)).join("")}</div></div>
    <div class="sc-row" aria-hidden="true"><span class="sc-side"></span><div class="sc-cells sc-marks">${weeks.map(markHtml).join("")}</div></div>
    ${phases.some((p) => p.phase) ? `<div class="sc-row" aria-hidden="true"><span class="sc-side"></span><div class="sc-cells sc-phases">${phases.map((p) => `<span class="${p.phase ? "sc-phase" : ""}" style="grid-column:${p.from + 1} / span ${p.length}"${p.phase ? ` title="${esc(phaseText(p.phase))}"` : ""}>${p.phase ? `<span>${esc(phaseText(p.phase))}</span>` : ""}</span>`).join("")}</div></div>` : ""}
    <div class="sc-row" aria-hidden="true"><span class="sc-side"></span><div class="sc-cells sc-months">${monthsHtml(weeks)}</div></div>
    ${s.fitness ? fitnessHtml(s) : ""}
  </div></div>`;
}

const unitOf = () => km(0).split(" ").pop();
const tick = (metric, v) => (metric === "load" ? number(v) : figure(metric, v).replace(/[.,]0$/, ""));

function legendHtml(s) {
  const { weeks } = s.data;
  const compare = s.opts.view === "compare";
  const key = (cls, text) => `<li><span class="sc-key ${cls}" aria-hidden="true"></span>${esc(text)}</li>`;
  const kinds = new Set(weeks.flatMap((w) => (w.races.length || w.kind === "race" ? ["race"] : w.ends ? ["ends"] : [w.kind])));
  const forms = compare
    ? [s.fresh ? "" : key("is-plan", t("New plan")), s.fresh ? "" : key("is-outline", t("Plan as it is now"))]
    : [weeks.some((w) => Object.keys(w.done).length) ? key("is-done", t("Done")) : "", weeks.some((w) => !began(s, w) && Object.keys(w.planned).length) ? key("is-plan", t("Planned")) : "", weeks.some((w) => began(s, w) && Object.keys(w.planned).length) ? key("is-outline", t("Plan of a week so far")) : ""];
  const marks = [
    kinds.has("race") ? `<li>${messageIcon("race", 14)}${esc(t("Race"))}</li>` : "",
    kinds.has("ends") ? `<li>${ENDS}${esc(t("Your block ends"))}</li>` : "",
    kinds.has("recovery") ? `<li>${messageIcon("recovery", 14)}${esc(t(WEEK_KINDS.recovery))}</li>` : "",
    kinds.has("taper") ? `<li>${TAPER}${esc(t(WEEK_KINDS.taper))}</li>` : "",
    weeks.some((w) => isEstimate(w.planned, s.metric) || isEstimate(w.was?.planned, s.metric)) ? key("is-estimate", t("Estimate from the week's target")) : "",
    missingText(s.data, s.metric) ? key("is-unknown", t("Part of it not known")) : "",
  ];
  const sports = familiesIn(s.data).map((f) => `<li data-sport="${colour(f)}"><span class="sc-key is-sport" aria-hidden="true"></span>${familyIcon(f)}${esc(familyLabel(f))}</li>`);
  return `<ul class="plain sc-legend" aria-label="${esc(t("Sports, from the bottom of a bar up"))}">${sports.join("")}</ul>
    <ul class="plain sc-legend" aria-label="${esc(t("What the marks mean"))}">${[...forms, ...marks].join("")}</ul>`;
}

// One week in words -------------------------------------------------------------------------

const about = (w) => once([weekKind(w) || w.kind || "", w.phase ? phaseText(w.phase) : "", ...w.races.map((r) => t("Race: {name}", { name: r.name })), w.ends ? t("Your block ends on {date}", { date: shortDate(w.ends) }) : ""]);

function weekSentence(s, i) {
  const w = s.data.weeks[i];
  const compare = s.opts.view === "compare";
  const plan = total(w.planned, s.metric);
  const parts = [`${weekName(w)}, ${shortDate(w.start)}`, i === s.now ? t("this week") : "", ...about(w)];
  const said = (side) => (allUnknown(side, s.metric) ? t("not known") : amount(s.metric, total(side, s.metric) ?? 0));
  if (compare && !s.fresh) parts.push(t("new {now}, now {was}", { now: said(w.planned), was: said(wasOf(w).planned) }));
  else {
    parts.push(isNum(plan) ? t("planned {amount}", { amount: amount(s.metric, plan) }) : Object.keys(w.planned).length ? t("planned, but not known how much") : t("nothing planned"));
    if (isEstimate(w.planned, s.metric)) parts.push(t("an estimate from the week's target"));
    if (w.start <= s.data.today && !compare) parts.push(allUnknown(w.done, s.metric) ? t("done, but not known how much") : t("done {amount}", { amount: said(w.done) }));
  }
  if ([w.planned, w.done].some((side) => missing(side, s.metric) && !allUnknown(side, s.metric))) parts.push(t("part of it not known"));
  return parts.filter(Boolean).join(", ");
}

function sessionHtml(x) {
  const got = x.done || x.planned || {};
  const bits = [isNum(got.s) ? hoursMinutes(got.s) : "", isNum(got.m) ? km(got.m, 1) : "", isNum(got.load) ? t("load {n}", { n: number(got.load) }) : got.twin ? "" : t("load not known"), got.twin ? t(TWICE_LABEL) : ""].filter(Boolean);
  const [icon, name] = statusOf(x) || [];
  const state = icon ? calIcon(icon, t(name), { cls: `cal-status is-${icon}` }) : "";
  return `<li data-sport="${colour(x.family)}">${familyIcon(x.family)}<span class="visually-hidden">${esc(familyLabel(x.family))}: </span><span class="sc-title">${esc(x.title || familyLabel(x.family))} ${keyIcon(x.key)}</span> ${state}<span class="sub">${esc(bits.join(" · "))}</span></li>`;
}

function daysHtml(sessions, empty) {
  if (!sessions.length) return `<p class="sub">${esc(empty)}</p>`;
  const days = [...new Set(sessions.map((x) => x.date))].sort();
  return `<dl class="sc-days">${days.map((d) => `<div><dt>${esc(shortDay(d))}</dt><dd><ul class="plain">${sessions.filter((x) => x.date === d).map(sessionHtml).join("")}</ul></dd></div>`).join("")}</dl>${statusKeyHtml(sessions)}`;
}

// The icons used above it, in words: a tooltip alone does not reach a finger.
function statusKeyHtml(sessions) {
  const used = [...new Set(sessions.map(statusOf).filter(Boolean))];
  return used.length ? `<p class="sub sc-legend">${used.map(([icon, name]) => `<span>${calIcon(icon, "", { hidden: true })} ${esc(t(name))}</span>`).join("")}</p>` : "";
}

/** The overview of the week at `i`: its numbers, its workouts and the way to the calendar. */
function overviewHtml(s) {
  const w = s.data.weeks[s.pick];
  if (!w) return "";
  const compare = s.opts.view === "compare";
  const beside = compare && !s.fresh;
  const over = !compare && w.start <= s.data.today;
  const sides = beside ? [[t("New"), w.planned], [t("Now"), wasOf(w).planned]] : over ? [[t("Planned"), w.planned], [t("Done"), w.done]] : [[t("Planned"), w.planned]];
  const cell = (side, metric) => {
    const v = total(side, metric);
    const part = missing(side, metric);
    return `<td>${isNum(v) ? esc(metric === "load" ? number(v) : amount(metric, v)) : part ? esc(t("not known")) : "–"}${isNum(v) && part ? ` <span class="sub">${esc(t("+ {n} not known", { n: part }))}</span>` : ""}${isEstimate(side, metric) ? ` <span class="sub">${esc(t("estimate"))}</span>` : ""}</td>`;
  };
  const coached = METRICS.map((m) => [m, valueOf(w.done, COACHING, m)]).filter(([, v]) => v);
  const plan = w.sessions.filter((x) => x.planned);
  const top = longest(w.sessions);
  const shown = w.start === s.own; // the page has this week's workouts already
  const facts = [
    top ? t("Longest: {name}, {time}", { name: top.title || familyLabel(top.family), time: hoursMinutes(top.seconds) }) : "",
    plan.length ? t("Days with a key or hard workout: {n}", { n: hardDays(w.sessions) }) : "",
    isEstimate(w.planned, "load") ? t("The planned load is an estimate from the week's target.") : "",
    coached.length ? t("Coaching, not in the totals: {amounts}", { amounts: [...coached.map(([m, v]) => amount(m, v)), w.done[COACHING].no_load ? t("load not known") : ""].filter(Boolean).join(", ") }) : "",
  ].filter(Boolean);
  const empty = Object.keys(w.planned).length ? t("Only a target for this week, no workouts yet.") : t("No workouts in this week.");
  return `<h3>${esc(weekName(w))} <span class="sub">${esc(shortDate(w.start))} – ${esc(shortDate(addDays(w.start, 6)))}</span></h3>
    ${about(w).length ? `<p>${esc(about(w).join(" · "))}</p>` : ""}
    <table class="sc-facts"><thead><tr><td></td>${sides.map(([name]) => `<th scope="col">${esc(name)}</th>`).join("")}</tr></thead>
      <tbody>${METRICS.map((m) => `<tr><th scope="row">${esc(m === "distance" ? t("Distance") : metricLabel(m))}</th>${sides.map(([, side]) => cell(side, m)).join("")}</tr>`).join("")}</tbody></table>
    ${facts.map((x) => `<p class="sub">${esc(x)}</p>`).join("")}
    ${beside && w.was ? `<h4>${esc(t("New plan"))}</h4>` : ""}${shown ? "" : daysHtml(w.sessions, empty)}
    ${beside && w.was ? `<details class="sc-was"><summary>${esc(t("Workouts of this week as it is now"))}</summary>${daysHtml(w.was.sessions, t("No workouts in this week."))}</details>` : ""}
    ${s.opts.calendar && !shown ? `<p><a href="#/schedule?view=week&date=${esc(w.start)}">${esc(t("This week in the calendar"))}</a></p>` : ""}`;
}

// The table ----------------------------------------------------------------------------------

/** The same numbers as a table, in the metric the bars show. */
export function tableHtml(data, metric, { view = "season", fresh = false } = {}) {
  const families = familiesIn(data).filter((f) => f !== COACHING);
  const beside = view === "compare" && !fresh;
  const second = beside ? (w) => wasOf(w).planned : (w) => w.done;
  const hasSecond = beside || (view !== "compare" && data.weeks.some((w) => Object.keys(w.done).length));
  const show = (v, part, estimate) => (isNum(v) ? `${esc(figure(metric, v))}${estimate ? ` <span class="sub">${esc(t("estimate"))}</span>` : ""}${part ? ` <span class="sub">${esc(t("+ {n} not known", { n: part }))}</span>` : ""}` : part ? esc(t("not known")) : "–");
  const part = (side, f) => missing(side?.[f] ? { [f]: side[f] } : {}, metric);
  const heads = [beside ? t("New") : t("Planned"), ...(hasSecond ? [beside ? t("Now") : t("Done")] : [])];
  const rows = data.weeks.map((w) => {
    const sides = hasSecond ? [w.planned, second(w)] : [w.planned];
    return `<tr><th scope="row">${esc(weekName(w))}<div class="sub">${esc(shortDate(w.start))}</div></th><td>${esc(about(w).join(" · ") || "–")}</td>
      ${sides.map((side) => `<td>${show(total(side, metric), missing(side, metric), isEstimate(side, metric))}</td>`).join("")}
      ${families.map((f) => sides.map((side) => `<td>${show(valueOf(side, f, metric), part(side, f), isEstimate(side, metric, f))}</td>`).join("")).join("")}</tr>`;
  }).join("");
  const unit = metric === "load" ? t("Load") : metric === "hours" ? t("Hours") : metricLabel("distance");
  return `<div class="table-wrap" tabindex="0" role="region" aria-label="${esc(t("Table of the weeks"))}"><table class="sc-table"><caption>${esc(t("{metric} per week", { metric: unit }))}</caption>
    <thead><tr><th scope="col" rowspan="2">${esc(t("Week"))}</th><th scope="col" rowspan="2">${esc(t("What kind of week"))}</th><th scope="colgroup" colspan="${heads.length}">${esc(t("Total"))}</th>${families.map((f) => `<th scope="colgroup" colspan="${heads.length}">${esc(familyLabel(f))}</th>`).join("")}</tr>
    <tr>${[null, ...families].map(() => heads.map((h) => `<th scope="col">${esc(h)}</th>`).join("")).join("")}</tr></thead><tbody>${rows}</tbody></table></div>`;
}

// The whole ----------------------------------------------------------------------------------

function toolsHtml(s) {
  const chips = METRICS.map((m) => `<button type="button" class="btn sc-metric" data-sc-metric="${m}" aria-pressed="${m === s.metric}">${esc(metricLabel(m))}</button>`).join("");
  const line = s.opts.loadFitness ? `<button type="button" class="btn sc-metric" data-sc-fitness aria-pressed="${s.fitness}">${esc(t("Fitness line"))}</button>` : "";
  return `<div class="sc-tools"><div role="group" aria-label="${esc(t("What the bars count"))}">${chips}</div>${line}</div>`;
}

function stepsHtml(s) {
  const last = s.data.weeks.length - 1;
  const at = s.pick;
  const button = (go, name, sign, off) => `<button type="button" class="btn icon-btn" data-sc-go="${go}" aria-label="${esc(name)}" title="${esc(name)}"${off ? ' aria-disabled="true"' : ""}><span aria-hidden="true">${sign}</span></button>`;
  return `<div class="sc-steps">${button("-1", t("Earlier week"), "‹", at === 0)}<span class="sub" data-sc-hint>${esc(at >= 0 ? weekName(s.data.weeks[at]) : t("Choose a week for its workouts"))}</span>${button("1", t("Later week"), "›", at === last)}${at >= 0 ? button("close", t("Close this week"), "✕", false) : ""}</div>`;
}

function bodyHtml(s) {
  const say = sentence(s.data, s.metric, { view: s.opts.view, index: s.around });
  const any = s.data.weeks.some((w) => Object.keys(w.planned).length || Object.keys(w.done).length || w.was);
  if (!any) return `<p class="sc-say">${esc(say)}</p>`;
  const unknown = missingText(s.data, s.metric);
  // A plan the athlete took short of its goal, or that a holiday makes tight, keeps saying so.
  return `<p class="sc-say">${esc(say)}</p>${s.data.short ? `<p class="sc-short">${esc(s.data.short)}</p>` : ""}
    ${s.opts.plain && s.metric === "load" ? `<p class="sub">${esc(t("Load is how long and how hard together: an easy hour counts for less than a hard one."))}</p>` : ""}
    ${s.opts.tools === false ? "" : toolsHtml(s)}
    ${plotHtml(s)}
    ${stepsHtml(s)}
    <div class="sc-week" data-sc-overview${s.pick >= 0 ? "" : " hidden"}>${overviewHtml(s)}</div>
    ${unknown ? `<p class="sub">${esc(unknown)}</p>` : ""}
    ${legendHtml(s)}
    <details class="sc-details" data-sc-table><summary>${esc(t("The weeks as a table"))}</summary></details>
    <p class="sub sc-status" role="status" aria-live="polite" data-sc-status></p>
    <p class="visually-hidden" role="status" data-sc-live></p>`;
}

/**
 * The chart of `data` ({ today, weeks }) as HTML; "" without weeks.
 * - `view`: "season"; "compare": a changed plan next to the plan as it is (`was` per week);
 *   "near": a few weeks around `around` (a Monday).
 * - `calendar`: the overview links to the week in the calendar (only where there is one).
 * - `loadFitness`: async () => data with `fitness` per week; gives the switch for the line.
 * - `open`: the week of `around` is open at once, without its workouts: the page shows them.
 * - `plain`: for who starts out: hours first, and the load with a word of explanation.
 * - `tools`: false leaves out the choice of load, hours and distance (the small tile).
 */
export function seasonChartHtml(data, { view = "season", around = "", calendar = false, loadFitness = null, open = false, tools = true, plain = false, label = "" } = {}) {
  if (!data?.weeks?.length) return "";
  const id = nextId++;
  const s = {
    data, opts: { view, calendar, loadFitness, tools, plain }, metric: firstMetric(data, (tools ? kept() : "") || (plain ? "hours" : "")), pick: -1, now: currentIndex(data),
    around: around ? data.weeks.findIndex((w) => w.start === around) : currentIndex(data), fitness: false,
    own: "", // the week whose workouts the page itself shows
    fresh: view === "compare" && !data.weeks.some((w) => w.was) && !data.has_plan,
  };
  if (open && s.around >= 0) Object.assign(s, { pick: s.around, own: around });
  drawn.set(id, s);
  if (drawn.size > 40) for (const k of drawn.keys()) { if (drawn.size <= 20) break; drawn.delete(k); }
  return `<section class="sc is-${view}" data-season-chart="${id}" aria-label="${esc(label || t("Season chart"))}">${bodyHtml(s)}</section>`;
}

// Working it ---------------------------------------------------------------------------------

const of = (target) => {
  const el = target?.closest?.("[data-season-chart]");
  const s = el && drawn.get(Number(el.dataset.seasonChart));
  return s ? { el, s } : null;
};

// Everything again (another metric, the fitness line), with the focus and an open table kept.
function redraw({ el, s }, focus) {
  const open = el.querySelector("[data-sc-table]")?.open;
  const left = el.querySelector(".sc-scroll")?.scrollLeft;
  el.innerHTML = bodyHtml(s);
  const table = el.querySelector("[data-sc-table]");
  if (open && table) table.open = true; // its toggle event fills it
  const scroll = el.querySelector(".sc-scroll");
  if (scroll && left) scroll.scrollLeft = left;
  if (focus) el.querySelector(focus)?.focus();
}

/** A season too long for the width scrolls inside its own frame: bring a week (this one) in view. */
export function showWeek(el, week = ".is-now") {
  const scroll = el?.querySelector(".sc-scroll");
  const col = scroll?.querySelector(week);
  if (col && scroll.scrollWidth > scroll.clientWidth) scroll.scrollLeft = col.offsetLeft - scroll.clientWidth / 2;
}

// Another week: only what says something about it changes, so the slider keeps its focus.
function pick({ el, s }, index, focus = "") {
  s.pick = index;
  for (const col of el.querySelectorAll("[data-sc-week]")) col.classList.toggle("is-picked", Number(col.dataset.scWeek) === index);
  const plot = el.querySelector("[data-sc-plot]");
  if (index >= 0) {
    plot.setAttribute("aria-valuenow", String(index + 1));
    plot.setAttribute("aria-valuetext", weekSentence(s, index));
    showWeek(el, `[data-sc-week="${index}"]`);
  }
  const box = el.querySelector("[data-sc-overview]");
  box.innerHTML = overviewHtml(s);
  box.hidden = index < 0;
  el.querySelector(".sc-steps").outerHTML = stepsHtml(s);
  if (focus) el.querySelector(focus)?.focus();
}

async function fitnessLine(found) {
  const { el, s } = found;
  const status = (text) => { const line = el.querySelector("[data-sc-status]"); if (line) line.textContent = text; };
  if (!s.fitness && !s.data.weeks.some((w) => w.fitness)) {
    if (s.loading) return;
    s.loading = true;
    status(t("Loading…"));
    try {
      const fresh = await s.opts.loadFitness();
      const by = new Map(fresh.weeks.map((w) => [w.start, w.fitness]));
      for (const w of s.data.weeks) w.fitness = by.get(w.start) || null;
    } catch {
      status(t("The fitness line could not be loaded."));
      return;
    } finally {
      s.loading = false;
    }
  }
  s.fitness = !s.fitness;
  if (el.isConnected) redraw(found, "[data-sc-fitness]");
}

function onClick(event) {
  const found = of(event.target);
  if (!found) return;
  const { s } = found;
  const button = event.target.closest("button");
  if (button?.dataset.scMetric) {
    const metric = button.dataset.scMetric;
    if (metric === s.metric) return;
    s.metric = metric;
    if (anyKnown(s.data, metric)) keep(metric);
    redraw(found, `[data-sc-metric="${metric}"]`);
  } else if (button && "scFitness" in button.dataset) {
    fitnessLine(found);
  } else if (button?.dataset.scGo) {
    const go = button.dataset.scGo;
    if (button.getAttribute("aria-disabled") === "true") return;
    if (go === "close") return pick(found, -1, "[data-sc-plot]");
    const from = s.pick >= 0 ? s.pick + Number(go) : Math.max(s.now, 0);
    pick(found, Math.max(0, Math.min(s.data.weeks.length - 1, from)), `[data-sc-go="${go}"]`);
    // The slider says its week by itself; a button does not.
    found.el.querySelector("[data-sc-live]").textContent = weekSentence(s, s.pick);
  } else {
    const column = event.target.closest("[data-sc-week]");
    if (column) pick(found, Number(column.dataset.scWeek) === s.pick ? -1 : Number(column.dataset.scWeek));
  }
}

const STEPS = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1, PageDown: -4, PageUp: 4, Home: -Infinity, End: Infinity };

function onKey(event) {
  if (!event.target.matches?.("[data-sc-plot]") || event.altKey || event.ctrlKey || event.metaKey) return;
  const found = of(event.target);
  if (!found) return;
  const { s } = found;
  const here = s.pick >= 0 ? s.pick : Math.max(s.now, 0);
  if (event.key in STEPS) {
    event.preventDefault();
    event.stopPropagation(); // the calendar's own arrow keys stay out of it
    pick(found, Math.max(0, Math.min(s.data.weeks.length - 1, here + STEPS[event.key])));
  } else if (event.key === "Enter" || event.key === " ") {
    event.preventDefault();
    pick(found, s.pick >= 0 ? -1 : here);
  }
}

// The table is made when it is opened: a season is hundreds of cells few people look at.
function onToggle(event) {
  const box = event.target;
  if (!box.matches?.("[data-sc-table]") || !box.open || box.querySelector("table")) return;
  const found = of(box);
  if (found) box.insertAdjacentHTML("beforeend", tableHtml(found.s.data, found.s.metric, { view: found.s.opts.view, fresh: found.s.fresh }));
}

if (typeof document !== "undefined") {
  document.addEventListener("click", onClick);
  document.addEventListener("keydown", onKey, true);
  document.addEventListener("toggle", onToggle, true);
}
