// Plan against done as bars: the one way the calendar shows progress, in the week view, on
// the "This week" tile of Today and under the month (week_view.js, pages/schedule.js). A row
// per sport and a total first: the sport's icon, a track whose fill is what was done, a tick
// where the plan says you should be by now, hatching when behind, and the hours as text
// ("3.5 / 5 h") with a status icon. Colour is never the only channel. `compact` is the same
// row at a smaller size where space is tight (the month on a phone); the encoding does not
// change. Time or Distance (#518): a chip pair in the key line chooses what the bars count; the
// choice is kept on the device and applies to every bar view at once. Sports the plan sets no
// distance for stay in time, marked with a clock. Every row has one accessible sentence; a row is a button when `filter` is given
// (a tap filters the days to that sport), else a plain image with the same name.
import { esc, number, distanceUnit, metresPerUnit } from "./format.js";
import { N, t } from "./i18n.js";
import { sportIcon, sportKey, sportLabel } from "./symbols.js";
import { calIcon, statusIcon } from "./calendar_icons.js";
import { chipsHtml, toggleChip } from "./chips.js";

const SPORT_STATE = { ahead: N("ahead of schedule"), on_track: N("on schedule"), behind: N("behind schedule") };
const KEEP = "vibesynergy-bars-unit";
const MODES = ["time", "distance"];

const hours = (seconds) => number((seconds || 0) / 3600, 1);
const dist = (metres) => number((metres || 0) / metresPerUnit(), 1);

// A small clock: this row is in time although the bars show distance.
const CLOCK = `<svg class="wv-timemark" viewBox="0 0 16 16" width="12" height="12" aria-hidden="true" focusable="false"><circle cx="8" cy="8" r="6.5" fill="none" stroke="currentColor" stroke-width="1.5"/><path d="M8 4.5V8l2.5 1.5" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>`;

const hasDistance = (s) => (s.goal_distance_m || 0) > 0;

/** Does this week's plan set a distance for any sport? */
export const progressHasDistance = (progress) => (progress?.sports || []).some(hasDistance);

/** The athlete's kept choice ("time", "distance") or "" when none was made. */
export function keptMode() {
  try {
    const kept = localStorage.getItem(KEEP);
    return MODES.includes(kept) ? kept : "";
  } catch {
    return "";
  }
}

/**
 * What the bars count: the kept choice, else distance when the plan sets one, else time.
 * `progress` is one week or a list of weeks (the month's Overview). A kept "distance" in a week
 * without any distance falls back to time for that week.
 */
export function barsMode(progress) {
  const list = (Array.isArray(progress) ? progress : [progress]).filter(Boolean);
  const any = list.some(progressHasDistance);
  const kept = keptMode();
  return (kept || (any ? "distance" : "time")) === "distance" && any ? "distance" : "time";
}

/** The sports that have something planned this week (in distance mode also a distance goal). */
export const sportsWithPlan = (progress, mode = "time") =>
  (progress?.sports || []).filter((s) => (s.goal_s || 0) > 0 || (mode === "distance" && hasDistance(s)));

// What a row counts: its figures and state in the mode, or in time when the sport has no distance.
function figures(s, mode, total) {
  const byDistance = mode === "distance" && (total ? (s.goal_distance_m || 0) > 0 : hasDistance(s));
  if (byDistance) {
    return { distance: true, goal: s.goal_distance_m || 0, done: s.done_distance_m || 0, expected: s.expected_distance_m || 0, state: s.distance_state || null, behind: s.behind_m || 0 };
  }
  return { distance: false, timeOnly: mode === "distance" && !total, goal: s.goal_s || 0, done: s.done_s || 0, expected: s.expected_s || 0, state: s.state || null, behind: s.behind_s || 0 };
}

const amount = (f, v) => (f.distance ? dist(v) : hours(v));
const unit = (f) => (f.distance ? distanceUnit() : t("h"));

function rowHtml(s, { filter, interactive, total = false, mode = "time" }) {
  const f = figures(s, mode, total);
  const scale = Math.max(f.goal, f.done, 1);
  const fill = Math.min(100, (f.done / scale) * 100).toFixed(1);
  const tick = Math.min(100, (f.expected / scale) * 100).toFixed(1);
  const behind = f.state === "behind";
  const name = total ? t("Total") : sportLabel(s.family);
  const label = [
    t("{sport}: {done} of {total} {unit} done, {expected} {unit} expected by now", { sport: name, done: amount(f, f.done), total: amount(f, f.goal), expected: amount(f, f.expected), unit: unit(f) }),
    f.timeOnly ? t("shown in time, no distance planned") : "",
    f.state ? t(SPORT_STATE[f.state]) : "",
  ].filter(Boolean).join(", ");
  const icon = total ? `<span class="wv-sigma" aria-hidden="true">Σ</span>` : `<span class="sport-icon" aria-hidden="true">${sportIcon(sportKey(s.family))}</span>`;
  const mark = behind ? statusIcon("behind") : f.state ? calIcon("done", t(SPORT_STATE[f.state]), { cls: "cal-status is-ok" }) : "";
  const body = `${icon}<span class="wv-track" aria-hidden="true"><span class="wv-fill" style="width:${fill}%"></span><span class="wv-tick" style="left:${tick}%"></span></span>
    <span class="wv-num">${mark}${f.timeOnly ? CLOCK : ""}<span>${esc(t("{done} / {total} {unit}", { done: amount(f, f.done), total: amount(f, f.goal), unit: unit(f) }))}</span></span>`;
  const state = f.state ? ` data-state="${esc(f.state)}"` : "";
  const by = ` data-unit="${f.distance ? "distance" : "time"}"`;
  if (total || !interactive) {
    const key = total ? "" : ` data-sport="${esc(sportKey(s.family))}"`;
    return `<li><span class="wv-sport${total ? " is-total" : ""}"${key}${state}${by} role="img" aria-label="${esc(label)}">${body}</span></li>`;
  }
  const key = sportKey(s.family);
  return `<li><button type="button" class="wv-sport" data-wv-filter="${esc(key)}" data-sport="${esc(key)}"${state}${by} aria-pressed="${filter === key}" aria-label="${esc(label)}">${body}</button></li>`;
}

/**
 * The key line: what the fill, the tick and the hatching mean, and the Time / Distance chips.
 * `progress` (one week or a list) tells whether a distance exists: without one the Distance
 * chip is greyed with its reason; `mode` is what the bars show.
 */
export function barsKeyHtml(progress = null, mode = null) {
  const list = (Array.isArray(progress) ? progress : [progress]).filter(Boolean);
  const any = list.some(progressHasDistance);
  const shown = mode || barsMode(list);
  let chips = chipsHtml("bars-unit", [shown], { legend: t("Count bars in"), none: null, single: true, hideLegend: true, values: [["time", t("Time"), t("Time")], ["distance", t("Distance"), t("Distance")]] });
  if (!any) chips = chips.replace('data-chip-value="distance"', `data-chip-value="distance" aria-disabled="true" data-why="${esc(t("This plan sets no distance."))}"`);
  return `<div class="wv-key-row"><p class="sub wv-key"><span class="wv-key-fill" aria-hidden="true"></span> ${esc(t("done"))} <span class="wv-key-tick" aria-hidden="true"></span> ${esc(t("where you would be now"))} <span class="wv-key-hatch" aria-hidden="true"></span> ${esc(t("hatched: behind"))}</p>
    <div class="wv-unit">${chips}<p class="sub wv-unit-why" role="status" aria-live="polite"></p></div></div>`;
}

// Every drawn list of bars, by id, so a change of unit can redraw them in place.
const drawn = new Map();
let nextId = 1;

/**
 * The bars of one week: the total row, then a row per sport with a plan. Empty without a plan.
 * `filter` (a sport key or "") makes the rows buttons; `compact` the smaller size; `key` adds
 * the key line (once per page where several weeks are shown); `label` names the list; `mode`
 * ("time", "distance") overrides what the bars count (a page of several weeks decides once).
 */
export function planBarsHtml(progress, { filter = null, compact = false, key = true, label = "", mode = null } = {}) {
  const shown = mode === "distance" && !progressHasDistance(progress) ? "time" : mode || barsMode(progress);
  const sports = sportsWithPlan(progress, shown);
  // A week that has a plan, but none in this unit (a distance goal only, counted in Time): keep
  // the list registered and the unit switch, and say why nothing is drawn.
  const anyPlan = sports.length || sportsWithPlan(progress, "distance").length;
  if (!anyPlan) return "";
  const options = { filter, compact, key: false, label, mode: null };
  const id = nextId++;
  drawn.set(id, { progress, options });
  if (drawn.size > 300) for (const [k] of drawn) { if (drawn.size <= 200) break; drawn.delete(k); }
  if (!sports.length) {
    const none = `<li class="sub wv-none">${esc(t("No time goal this week; this plan sets a distance."))}</li>`;
    return `<ul class="plain wv-sports${compact ? " is-compact" : ""}" data-bars="${id}" data-bars-mode="${shown}" aria-label="${esc(label || t("Plan against done"))}">${none}</ul>${key ? barsKeyHtml(progress, shown) : ""}`;
  }
  const interactive = filter !== null;
  const rows = [rowHtml(progress.totals || {}, { filter, interactive, total: true, mode: shown }), ...sports.map((s) => rowHtml(s, { filter, interactive, mode: shown }))].join("");
  return `<ul class="plain wv-sports${compact ? " is-compact" : ""}" data-bars="${id}" data-bars-mode="${shown}" aria-label="${esc(label || t("Plan against done"))}">${rows}</ul>${key ? barsKeyHtml(progress, shown) : ""}`;
}

// A click on a Time / Distance chip, anywhere: keep the choice, redraw every list of bars in
// place and bring the other chip pairs into line. The chips stay as they are, so focus stays.
function onUnitClick(event) {
  const group = event.target.closest?.('[data-chips="bars-unit"]');
  if (!group) return;
  const why = group.parentElement.querySelector(".wv-unit-why");
  if (why) why.textContent = "";
  const before = group.querySelector('[data-chip-value][aria-pressed="true"]')?.dataset.chipValue;
  if (!toggleChip(event, (text) => { if (why) why.textContent = text; })) return;
  const pressed = group.querySelector('[data-chip-value][aria-pressed="true"]')?.dataset.chipValue;
  if (!MODES.includes(pressed) || pressed === before) return;
  try {
    localStorage.setItem(KEEP, pressed);
  } catch {
    // private window: it applies to this page only
  }
  for (const other of document.querySelectorAll('[data-chips="bars-unit"]')) {
    for (const chip of other.querySelectorAll("[data-chip-value]")) chip.setAttribute("aria-pressed", String(chip.dataset.chipValue === pressed));
  }
  redrawBars(pressed);
}

function redrawBars(kept) {
  for (const list of document.querySelectorAll("[data-bars]")) {
    const found = drawn.get(Number(list.dataset.bars));
    if (!found) continue;
    const html = planBarsHtml(found.progress, { ...found.options, mode: kept });
    drawn.delete(Number(list.dataset.bars));
    if (html) list.outerHTML = html;
    else list.replaceChildren();
  }
}

if (typeof document !== "undefined") document.addEventListener("click", onUnitClick, true);
