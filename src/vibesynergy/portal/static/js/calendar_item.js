// The item sheet (#424 phase b): one form for every calendar item and every race, like an
// item in a phone calendar. ✕ on the left closes without saving, ✓ on the right saves; there
// is no Save button below and no reason field. On a phone it is a full-screen sheet, on a
// wide screen a panel on the right with the calendar still in view. A new one starts with a
// choice on top, "Calendar item" or "Race"; an existing one keeps its type (a calendar item
// never becomes a race, nor the other way round).
// A calendar item has a title, its start and end (or All day), Repeat, a location, its kind
// with one line on what it does to the plan (a Note does nothing to load or plan), its
// workout and its notes and link. A race has a distance, sport, priority A/B/C with one line
// each and a goal time instead of Repeat, kind and workout. Saving one date of a repeating
// item, or deleting it, asks "Only this one" or "This and all following" (the #442 scopes).
// The workout: build it now (sport, minutes and one line on what it is), pick a ready one
// from the library, or let the AI coach make it (the chat opens with the request written
// out); "Repeat the workout too" decides whether a repeating item carries it on every date.
// An item from RunSynergy keeps its source: its title, time, kind and repeat are read only
// here and it cannot be deleted here; its notes and its workout are yours, never sent back
// and never overwritten by a sync (the server keeps to the same rule).
// The sport (#424 sport addendum, calendar_sport.js): a workout, group training, training you
// give and a race have one, right under the kind; the item and its workout always have the
// same sport, so changing it with a workout linked asks first (keep, unlink, or let the AI
// coach make one in the new sport, with Undo). A race's sport decides its distances (from the
// KB article race-formats) and, for multisport, its format and legs. A field a kind or sport
// hides keeps its value while the sheet is open and is dropped on save.
// Races and events save through the races/… API (the calendar_item table, #424 phase d1).
// A workout of the plan opens this sheet too (#424 phase d2, plan_item.js): its calendar
// part and its workout part, changed through the plan. Every item that is not new shows one
// line under its title on where it comes from (the plan, you, RunSynergy or the AI coach).
import { sidePanelFits } from "./side_panel.js";
import { get, meta as loadMeta, post } from "./api.js";
import { chipValues, chipsHtml, toggleChip } from "./chips.js";
import { bindLibraryBoxes, libraryBoxHtml } from "./workout_library_save.js";
import { workoutHtml } from "./workout_text.js";
import { ADJUST_KINDS, CODES, adjustLine, adjustText, askCoachText, repeatText, sessionText } from "./event_repeat.js";
import { dropUnsaved, fillForm, keepUnsaved, markDirty, offerRestore, snapshotOf, storedUnsaved } from "./dirty_forms.js";
import { addDays, clockOfMinutes, distance, esc, fromInput, inputQuestion, isNum, isoToday, number, parseClock, parseDecimal, shortDay } from "./format.js";
import { hasSport, legGoalsHtml, templateFits, legName, legsForSave, legsOf, pickRadio, raceSportHtml, readLegs, redrawSportChips, rememberSport, sportName, sportRowHtml, standardOf, suggestedSport, syncGroups } from "./calendar_sport.js";
import { N, language, t } from "./i18n.js";
import { ORIGIN_LABELS } from "./calendar_icons.js";
import { ITEM_KINDS, KIND_LABELS, kindLabel } from "./calendar_kinds.js";
import { openPlanSheet } from "./plan_item.js";
import { raceChatRequest, raceTalkButtonHtml } from "./race_chat.js";

export { ITEM_KINDS, KIND_LABELS, kindLabel };

/** The id of a plan workout as a calendar item (#424 phase d2): `plan:<session id>`. */
export const PLAN_PREFIX = "plan:";

// What each kind does to the plan, in one line under the kind (the numbers behind it are in
// the KB article event-kinds).
const KIND_HINTS = {
  race: N("Race: your plan builds up to it, with a taper and recovery."),
  workout: N("Workout: your own training at a set time; its workout decides the load."),
  camp: N("Training camp: a lot of training in a few days; your weeks around it are adjusted to it."),
  tocht: N("Challenge: no race, but a real effort; your week is adjusted to it."),
  group_training: N("Group training: you train along in a group; it counts as a session of your week."),
  coaching_session: N("Coaching a session: you are the coach; nothing moves, it counts as moderate load."),
  unavailable: N("Not available: you are not planned on these days."),
  other: N("Note: only in your calendar; it does nothing to your load or plan."),
};
// The kinds with a load estimate of their own the athlete may set (#451), and the words for
// the levels and for what an occurrence turned out to be.
const LOAD_KINDS = ["group_training", "coaching_session", "tocht"];
const LOAD_NAMES = { easy: N("load level: light"), moderate: N("load level: moderate"), hard: N("load level: hard") };
const levelName = (level) => (LOAD_NAMES[level] ? t(LOAD_NAMES[level]) : "");
/** One line on an occurrence: its estimate before, what was measured after, or that nothing
 * was recorded (the RPE of a manual activity counts then). */
export function outcomeLine(effect) {
  const o = effect?.outcome;
  if (!o) return "";
  if (o.state === "measured") return o.level ? t("Measured: {level}.", { level: levelName(o.level) }) : t("Measured, but without a load or an RPE: add an RPE to the activity.");
  const level = levelName(o.level);
  const line = o.state === "not_recorded"
    ? t("Not recorded: add a manual activity for it and its RPE counts. Estimate: {level}.", { level })
    : t("Estimate: {level}.", { level });
  // Learned from what was measured, it can say something else than the steps the plan gives.
  const learned = effect.load_source === "series" && effect.learned_from;
  return learned ? `${line} ${t("That is from what you did here before ({n} times); the steps of the workout are a guide.", { n: effect.learned_from })}` : line;
}
const PRIORITY_HINTS = {
  A: N("A: your whole plan works towards it, with a taper before it."),
  B: N("B: an important race; your plan makes room for it."),
  C: N("C: a race as training; your plan keeps going."),
};
const PRIORITY_ASK = N("How important is this race? A: your whole plan works towards it. B: important. C: as training.");
const EVERY = [1, 2, 3, 4];
// A small note icon (Lucide "sticky-note", ISC licence), decorative.
export const NOTE_ICON = `<svg class="ds-i" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="M16 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V8Z"/><path d="M15 3v4a2 2 0 0 0 2 2h4"/></svg>`;

const isOccurrence = (id) => /@\d{4}-\d{2}-\d{2}$/.test(id || "");
const weekdayOf = (iso) => (new Date(`${iso}T00:00:00Z`).getUTCDay() + 6) % 7;
const toMinutes = (hhmm) => {
  const [h, m] = String(hhmm || "").split(":").map(Number);
  return Number.isFinite(h) && Number.isFinite(m) ? h * 60 + m : null;
};
// Kept unsaved input of the open sheet, for after a reload (#266, interface rule 4).
const UNSAVED = "item-sheet";
const clockOf = (minutes) => `${String(Math.floor(minutes / 60) % 24).padStart(2, "0")}:${String(minutes % 60).padStart(2, "0")}`;

/** `item` with the proposed fields of `fill`; on another day it still lasts as many days. */
export function filled(item, fill) {
  const days = fill.date && item.end_date ? Math.round((Date.parse(fill.date) - Date.parse(item.date)) / 86400000) : 0;
  // A goal time belongs to the distance it was set for.
  const other = item.goal_time && ["distance_m", "legs", "sport"].some((k) => k in fill && JSON.stringify(fill[k]) !== JSON.stringify(item[k]));
  return { ...item, ...(other ? { goal_time: null } : {}), ...fill, ...(days ? { end_date: addDays(item.end_date, days) } : {}) };
}

/** The goal time to show when the distance of a race changes: the stored one goes with the
 * stored distance, and one that was typed stays. */
export function goalFor(item, metres, typed) {
  if (!item.goal_time || !item.distance_m) return typed;
  const same = Math.abs((metres || 0) - item.distance_m) < 1;
  if (same) return typed || item.goal_time;
  return typed === item.goal_time ? "" : typed;
}

/** Where the end of a new item goes when its start moves, for as long as the person has not
 * set the end: `length` minutes after the start, on the next day when it passes midnight.
 * `start` in minutes after midnight, null for an all-day item (it ends on its own day). */
export function endFor(date, start, length) {
  if (!date) return null;
  if (start === null || !isNum(length)) return { day: date, time: null };
  const end = start + length;
  return { day: addDays(date, Math.floor(end / 1440)), time: clockOf(end) };
}

/** One line for a race card: "Sat 31 Dec · 10 km · goal 0:45:00". */
export function raceLine(item) {
  const km = isNum(item.distance_m) ? distance(item.distance_m, item.distance_m % 1000 ? 1 : 0) : "";
  return [shortDay(item.date), item.location || "", km, item.goal_time ? t("goal {time}", { time: item.goal_time }) : t("no goal time")].filter(Boolean).join(" · ");
}

// The lists the form needs (kinds, sports, the workout sports), read once.
let lists = null;
function loadLists() {
  lists ||= get("races").then((r) => r.data, () => ({}));
  return lists;
}
// Read each time the library is opened: a workout copied or written since is in it (#443).
function loadLibrary() {
  return get("workout-library", { lang: language() }).then((r) => r.data.templates || [], () => []);
}

// What the page says after a save or delete: one line with Undo and, for a kind the plan
// can absorb better, the AI coach's offer. Kept here until the page has drawn itself again.
let notice = null;
// A notice is of the page it was made on: on another page it says nothing any more.
const pageNow = () => globalThis.location?.hash.split("?")[0] || "";
const say = (html) => { notice = { html, page: pageNow() }; };

function options(pairs, current) {
  return pairs.map(([value, label]) => `<option value="${esc(value)}"${String(value) === String(current ?? "") ? " selected" : ""}>${esc(label)}</option>`).join("");
}

// A date that reads in the region's format; the real date field lies over it.
export function dayChip(name, value, label) {
  return `<span class="item-chip item-day"><span aria-hidden="true" data-day-shown="${name}">${esc(value ? shortDay(value) : "")}</span><input type="date" name="${name}" value="${esc(value || "")}" aria-label="${esc(label)}" required></span>`;
}

// A clock time in the region's clock (24-hour by default), typed: a native time field shows
// AM/PM in some browsers whatever the region says. Read back with parseClock.
export function timeChip(name, value, label) {
  const shown = value ? clockOfMinutes(toMinutes(value)) : "";
  return `<input class="item-chip item-time" name="${name}" value="${esc(shown)}" aria-label="${esc(label)}" inputmode="numeric" autocomplete="off" maxlength="8" placeholder="${esc(clockOfMinutes(19 * 60))}" data-timed>`;
}

function repeatRowHtml(v, occurrence) {
  if (occurrence) {
    // One date of a repeating item: the pattern is the series'; it is changed on its own.
    return `<div class="item-row"><span class="item-k">${esc(t("Repeat"))}</span><span class="item-v">${esc(repeatText(v.series_repeat || v.repeat))}</span></div>`;
  }
  const rule = v.repeat;
  const on = Boolean(rule?.byday?.length);
  const every = Number(rule?.interval || 1);
  const choices = [...new Set([...EVERY, every])].sort((a, b) => a - b);
  const how = options([["", t("Never")], ...choices.map((n) => [n, n === 1 ? t("Every week") : t("Every {n} weeks", { n })])], on ? every : "");
  const picked = on ? rule.byday.map((c) => String(CODES.indexOf(c))) : v.date ? [String(weekdayOf(v.date))] : [];
  const until = rule?.until || "";
  return `<div class="item-row" data-event-only><label class="item-k" for="item-repeat">${esc(t("Repeat"))}</label><select class="item-select" id="item-repeat" name="repeat_every">${how}</select></div>
    <div class="item-more" data-repeat-more${on ? "" : " hidden"}>
      ${chipsHtml("repeat_days", picked, { legend: t("On which days"), none: null, min: 1 })}
      <fieldset class="field event-ends"><legend>${esc(t("Ends"))}</legend>
        <label><input type="radio" name="repeat_ends" value="never"${until ? "" : " checked"}> ${esc(t("Never"))}</label>
        <label><input type="radio" name="repeat_ends" value="on"${until ? " checked" : ""}> ${esc(t("On a date"))}</label>
        <div class="field" data-repeat-until${until ? "" : " hidden"}><label for="item-until">${esc(t("Last date"))}</label><input id="item-until" name="repeat_until" type="date" value="${esc(until)}"></div>
      </fieldset>
    </div>`;
}

function raceBlockHtml(v) {
  const priority = ["A", "B", "C"].map((p) => `<label class="item-pick item-priority"><input type="radio" name="priority" value="${p}"${v.priority === p ? " checked" : ""}><span>${p}</span></label>`).join("");
  return `<div class="item-block" data-race-only>
      <fieldset class="item-row item-big"><legend class="item-k">${esc(t("Priority"))}</legend>
        <div class="item-picks item-priorities">${priority}</div>
        <p class="item-eff" data-priority-hint>${esc(v.priority ? t(PRIORITY_HINTS[v.priority]) : t(PRIORITY_ASK))}</p>
      </fieldset>
      <div class="item-row"><label class="item-k" for="item-goal">${esc(t("Goal time"))}</label><input class="item-chip" id="item-goal" name="goal_time" inputmode="numeric" placeholder="0:45:00" aria-describedby="item-goal-hint" value="${esc(v.goal_time || "")}"></div>
      <p class="item-eff item-pad" id="item-goal-hint">${esc(t("Hours, minutes and seconds, may stay empty."))}</p>
      <div data-leg-goals-slot></div>
    </div>`;
}

/** The linked workout's steps, with an explicit-Save editor for its name and steps. */
function linkedWorkoutHtml(session) {
  return `<div class="item-workout-text" data-workout-steps>${workoutHtml(session.description || "", session.sport)}</div>
      <div class="item-row"><button class="btn small" type="button" data-workout-edit aria-expanded="false" aria-controls="item-wedit">${esc(t("Edit the workout"))}</button></div>
      <div class="item-more" id="item-wedit" data-workout-editor hidden>
        <div class="item-row"><label class="item-k" for="item-wedit-name">${esc(t("Workout name"))}</label><input id="item-wedit-name" data-wedit-name maxlength="200" autocomplete="off" value="${esc(session.name || "")}"></div>
        <div class="item-row"><label class="item-k" for="item-wedit-steps">${esc(t("Steps"))}</label><textarea id="item-wedit-steps" data-wedit-steps rows="8" maxlength="8000" spellcheck="false">${esc(session.description || "")}</textarea></div>
        <div class="item-row"><button class="btn primary small" type="button" data-wedit-save>${esc(t("Save workout"))}</button> <button class="btn small" type="button" data-wedit-cancel>${esc(t("Cancel"))}</button></div>
        <p class="item-eff item-pad" role="status" data-wedit-said hidden></p>
      </div>`;
}

export function workoutBlockHtml(v, { fromSource = false } = {}) {
  const session = v.session;
  const remove = session && v.can_remove !== false ? `<button class="btn small danger" type="button" data-workout-remove>${esc(fromSource ? t("Delete workout") : t("Remove workout"))}</button>` : "";
  return `<div class="item-block" data-event-only data-workout-box>
      <div class="item-row"><span class="item-k" id="item-workout-label">${esc(t("Workout"))}</span>
        <span class="item-v" data-workout-shown>${esc(session ? sessionText(session) : t("None"))}</span>
        <span class="item-v item-todo" data-workout-todo hidden>${esc(t("Workout still to add"))}</span>
        <button class="btn small" type="button" data-workout-add aria-describedby="item-workout-label" aria-expanded="false">${esc(session ? t("Change") : t("Add"))}</button></div>
      ${remove ? `<div class="item-row">${remove}</div>` : ""}
      ${session ? `<label class="item-row"><span class="item-k">${esc(t("Counts toward your weekly hours"))}</span><input class="item-switch" type="checkbox" role="switch" name="counts_hours" aria-describedby="item-counts-hint"${v.counts_toward_hours === false ? "" : " checked"}></label>
      <p class="item-eff item-pad" id="item-counts-hint">${esc(t("Off: this training comes on top of the hours you chose. Your plan follows the next time it is built."))}</p>` : ""}
      ${session?.session_id ? linkedWorkoutHtml(session) : ""}
      ${session?.session_id ? libraryBoxHtml(session.session_id) : ""}
      ${session?.session_id && v.can_skip ? `<div class="item-row"><button class="btn small" type="button" data-workout-skip aria-expanded="false" aria-controls="item-skip-ask">${esc(t("Skip this session"))}</button></div>
      <div class="item-more" id="item-skip-ask" data-workout-skip-ask role="group" aria-labelledby="item-skip-hint" hidden>
      <p class="item-eff item-pad" id="item-skip-hint">${esc(t("Only this training leaves your plan and linked services; the item stays in your calendar."))}</p>
        <div class="item-row"><button class="btn small" type="button" data-workout-skip-yes>${esc(t("Skip this session"))}</button> <button class="btn small" type="button" data-workout-skip-no>${esc(t("Cancel"))}</button></div>
      </div>` : ""}
      ${fromSource && session ? `<p class="item-eff item-pad">${esc(t("Delete the workout and it is not on your watch. You can have it made again later."))}</p>` : ""}
      <div class="item-choose" data-workout-choose role="group" aria-label="${esc(t("Add a workout to this item"))}" hidden>
        <button class="btn" type="button" data-workout-mode="build">${esc(t("Build it now"))}</button>
        <button class="btn" type="button" data-workout-mode="library">${esc(t("Pick from the library"))}</button>
        <button class="btn" type="button" data-workout-mode="coach">${esc(t("Let the AI coach make it"))}</button>
      </div>
      <div class="item-more" data-workout-more hidden>
        <p class="item-eff item-pad" data-workout-sport></p>
        <div class="item-row"><label class="item-k" for="item-wmin">${esc(t("Minutes"))}</label><input class="item-chip" id="item-wmin" name="session_minutes" type="number" inputmode="numeric" min="5" max="1440" step="5" value="${esc(String(session?.duration_min ?? 60))}"></div>
        <div class="item-row" data-mode-only="build"><label class="item-k" for="item-what">${esc(t("What it is"))}</label><input id="item-what" name="workout_what" maxlength="200" autocomplete="off" placeholder="${esc(t("easy run with the group"))}"></div>
        <div class="item-row" data-mode-only="library"><label class="item-k" for="item-template">${esc(t("Ready workout"))}</label><select class="item-select" id="item-template" name="template_id"><option value="">${esc(t("Loading…"))}</option></select> <a class="item-link" href="#/workouts" data-open-library>${esc(t("Open the library"))}</a></div>
        <p class="item-eff item-pad" data-mode-only="coach">${esc(t("After saving, the chat opens with the request for your AI coach written out."))}</p>
        <label class="item-row item-check" data-repeat-workout hidden><input type="checkbox" name="repeat_workout" checked> ${esc(t("Repeat the workout too"))}</label>
      </div>
    </div>`;
}

function sheetHtml(v, { isNew, race, fromSource, suggested, talk = "" }) {
  const occurrence = isOccurrence(v.id);
  const kind = race ? "race" : v.kind || "other";
  const allDay = !isNew && !v.start_time;
  const start = v.start_time || "";
  const startMin = toMinutes(start);
  const endMin = startMin !== null && isNum(v.duration_min) ? startMin + v.duration_min : null;
  const endDay = endMin !== null && endMin >= 1440 ? addDays(v.date, 1) : v.end_date || v.date;
  const end = endMin !== null ? clockOf(endMin) : "";
  const title = isNew ? t("New") : fromSource ? t("Item") : v.name;
  const lock = fromSource ? " disabled" : "";
  const seg = isNew && !v.fixedType
    ? `<fieldset class="item-seg"><legend class="visually-hidden">${esc(t("Type"))}</legend>
        <label><input type="radio" name="item_type" value="item"${race ? "" : " checked"}><span>${esc(t("Calendar item"))}</span></label>
        <label><input type="radio" name="item_type" value="race"${race ? " checked" : ""}><span>${esc(t("Race"))}</span></label></fieldset>`
    : "";
  const name = fromSource
    ? `<div class="item-row"><span class="item-ttl">${esc(v.name)}</span> <span class="chip from-runsynergy">${esc(t("From RunSynergy"))}</span></div>`
    : `<div class="item-row"><input class="item-ttl" name="name" maxlength="200" autocomplete="off" placeholder="${esc(t("Title"))}" aria-label="${esc(t("Title"))}" value="${esc(v.name || "")}"></div>`;
  const kindRow = fromSource
    ? `<div class="item-row"><span class="item-k">${esc(t("Kind"))}</span><span class="item-v"><span class="item-dot" data-kind="${esc(kind)}"></span>${esc(kindLabel(kind))}</span></div>`
    : `<div class="item-block item-kind" data-event-only><div class="item-row item-big"><label class="item-k" for="item-kind">${esc(t("Kind"))}</label>
        <span class="item-v"><span class="item-dot" data-kind-dot data-kind="${esc(v.kind || "other")}"></span><select class="item-select" id="item-kind" name="kind" aria-describedby="item-kind-hint">${options(ITEM_KINDS.map((k) => [k, kindLabel(k)]), v.kind || "other")}</select></span>
        <p class="item-eff" id="item-kind-hint">${esc(t(KIND_HINTS[v.kind || "other"]))}</p>
        <p class="item-eff" data-outcome${outcomeLine(v.effect) ? "" : " hidden"}>${esc(outcomeLine(v.effect))}</p></div>
        <div class="item-row" data-load-row><label class="item-k" for="item-load">${esc(t("Estimate"))}</label>
        <select class="item-select" id="item-load" name="load">${options([["", t("As the kind says")], ...Object.keys(LOAD_NAMES).map((k) => [k, levelName(k)])], v.load)}</select></div></div>
      <div class="item-block item-kind" data-race-only><div class="item-row item-big"><span class="item-k">${esc(t("Kind"))}</span>
        <span class="item-v"><span class="item-dot" data-kind="race"></span>${esc(t("Race"))}</span><p class="item-eff">${esc(t(KIND_HINTS.race))}</p></div></div>
`;
  const sportRow = sportRowHtml(v, { race, fromSource, suggested });
  return `<form class="item-sheet-form" novalidate data-dirty-key="${UNSAVED}" data-hold-refresh data-item-form="${esc(v.id || "")}"${occurrence ? " data-occurrence" : ""}${fromSource ? " data-from-source" : ""} aria-labelledby="item-sheet-title">
    <div class="item-head">
      <button class="item-round" type="button" data-item-close aria-label="${esc(t("Close without saving"))}">✕</button>
      <h2 id="item-sheet-title">${esc(title)}</h2>
      <button class="item-round item-ok" type="submit" aria-label="${esc(t("Save"))}"${fromSource ? " disabled" : ""}>✓</button>
    </div>
    <div class="notice item-leave" data-item-leave role="group" aria-labelledby="item-leave-text" hidden>
      <p id="item-leave-text">${esc(t("You have unsaved changes here. Close without saving?"))}</p>
      <p class="actions"><button class="btn primary" type="button" data-item-leave-yes>${esc(t("Close without saving"))}</button>
      <button class="btn" type="button" data-item-leave-no>${esc(t("Keep editing"))}</button></p></div>
    ${seg}
    <div class="item-block">${name}</div>
    ${!isNew && !fromSource && ORIGIN_LABELS[v.origin] ? `<p class="item-eff item-pad item-origin" data-item-origin>${esc(t(ORIGIN_LABELS[v.origin]))}</p>` : ""}
    <div class="item-block item-bar" data-kind-bar data-kind="${esc(kind)}">
      ${fromSource ? kindRow : ""}
      <div class="item-row"><span class="item-k">${esc(t("Starts"))}</span><span class="item-v">${dayChip("date", v.date, t("Start date"))}${timeChip("start_time", start, t("Start time"))}</span></div>
      <div class="item-row"><span class="item-k">${esc(t("Ends"))}</span><span class="item-v">${dayChip("end_day", endDay, t("End date"))}${timeChip("end_time", end, t("End time"))}</span></div>
      <label class="item-row"><span class="item-k">${esc(t("All day"))}</span><input class="item-switch" type="checkbox" role="switch" name="all_day"${allDay ? " checked" : ""}></label>
      ${fromSource ? (v.repeat || v.series_repeat ? repeatRowHtml(v, true) : "") : repeatRowHtml(v, occurrence)}
    </div>
    ${fromSource ? `<p class="item-eff item-pad">${esc(t("These come from RunSynergy and are changed there, its sport too. This item cannot be deleted here."))}</p>` : ""}
    <div class="item-block"><div class="item-row"><label class="item-k" for="item-location">${esc(t("Location"))}</label><input id="item-location" name="location" maxlength="200" placeholder="${esc(t("Add"))}" value="${esc(v.location || "")}"${lock}></div></div>
    ${fromSource ? "" : kindRow}
    <p class="item-eff item-pad item-said" data-kind-said aria-live="polite"></p>
    ${sportRow}
    <div class="item-block item-sport-fields" data-sport-fields></div>
    <div class="item-ask" data-sport-ask role="group" aria-labelledby="item-ask-text" hidden><p id="item-ask-text" data-ask-text></p><div data-ask-choices></div></div>
    ${race || isNew ? raceBlockHtml(v) : ""}
    ${race && !isNew ? "" : workoutBlockHtml(v, { fromSource })}
    ${talk ? `<div class="item-row" data-race-talk-row>${talk}</div>` : ""}
    <div class="item-block">
      <div class="item-row item-big"><label class="item-k" for="item-notes">${esc(t("Notes"))}</label><textarea id="item-notes" name="notes" rows="2" maxlength="2000">${esc(v.notes || "")}</textarea></div>
      <div class="item-row"><label class="item-k" for="item-url">${esc(t("Link"))}</label><input id="item-url" name="url" type="url" maxlength="500" placeholder="https://" value="${esc(v.url || "")}"${lock}></div>
    </div>
    <p class="notice warning" data-item-error role="alert" tabindex="-1" hidden></p>
    ${isNew || fromSource ? "" : `<button class="item-dest" type="button" data-item-delete>${esc(race ? t("Delete race") : t("Delete item"))}</button>`}
    <div class="item-scope" data-item-scope role="group" aria-labelledby="item-scope-text" hidden>
      <p id="item-scope-text" data-scope-text></p>
      <button class="btn" type="button" data-scope-pick="one">${esc(t("Only this one"))}</button>
      <button class="btn" type="button" data-scope-pick="following">${esc(t("This and all following"))}</button>
      <button class="btn" type="button" data-scope-pick="">${esc(t("Cancel"))}</button>
    </div>
  </form>`;
}

// Show what fits the choices: race or item fields, times or All day, the repeat's days, the
// kind's line and colour, the workout's mode.
function sync(form) {
  const race = form.elements.item_type ? form.elements.item_type.value === "race" : form.dataset.race === "1";
  form.dataset.race = race ? "1" : "";
  for (const el of form.querySelectorAll("[data-race-only]")) el.hidden = !race;
  for (const el of form.querySelectorAll("[data-event-only]")) el.hidden = race;
  const kind = race ? "race" : form.elements.kind?.value || form.querySelector("[data-kind-bar]").dataset.kind;
  form.querySelector("[data-kind-bar]").dataset.kind = kind;
  const dot = form.querySelector("[data-kind-dot]");
  if (dot) dot.dataset.kind = kind;
  const hint = form.querySelector("#item-kind-hint");
  if (hint && !race) hint.textContent = t(KIND_HINTS[kind] || KIND_HINTS.other);
  for (const el of form.querySelectorAll("[data-load-row]")) el.hidden = race || !LOAD_KINDS.includes(kind);
  const allDay = form.elements.all_day.checked;
  for (const el of form.querySelectorAll("[data-timed]")) el.hidden = allDay;
  for (const name of ["date", "end_day"]) {
    const shown = form.querySelector(`[data-day-shown="${name}"]`);
    if (shown) shown.textContent = form.elements[name].value ? shortDay(form.elements[name].value) : "";
  }
  const every = form.elements.repeat_every;
  const more = form.querySelector("[data-repeat-more]");
  if (every && more) {
    more.hidden = !every.value;
    form.querySelector("[data-repeat-until]").hidden = form.querySelector('input[name="repeat_ends"]:checked')?.value !== "on";
  }
  // Only a workout, group training, training given and race have a sport and a workout
  // (board 6): the whole block goes, its values stay until the sheet is saved.
  const sporty = hasSport(kind);
  for (const el of form.querySelectorAll("[data-sport-block], [data-sport-fields]")) el.hidden = !sporty || (el.matches("[data-sport-fields]") && !el.childElementCount);
  syncGroups(form);
  const priority = form.querySelector('input[name="priority"]:checked')?.value;
  const priorityHint = form.querySelector("[data-priority-hint]");
  if (priorityHint) priorityHint.textContent = priority ? t(PRIORITY_HINTS[priority]) : t(PRIORITY_ASK);
  const box = form.querySelector("[data-workout-box]");
  if (box && !race) box.hidden = !sporty;
  // A Workout item is about its workout: the row stands out, and without one yet it says so
  // and shows the three ways to add it at once.
  if (box) {
    const main = !race && kind === "workout";
    const none = !form.dataset.workoutMode && (form.dataset.workoutRemoved || !form.dataset.hasSession);
    box.classList.toggle("item-workout-main", main);
    form.querySelector("[data-workout-todo]").hidden = !(main && none);
    form.querySelector("[data-workout-shown]").hidden = main && none;
    const choose = form.querySelector("[data-workout-choose]");
    if (main && none && !form.dataset.chooseClosed) {
      choose.hidden = false;
      form.querySelector("[data-workout-add]").setAttribute("aria-expanded", "true");
    }
  }
  const mode = form.dataset.workoutMode || "";
  for (const el of form.querySelectorAll("[data-mode-only]")) el.hidden = el.dataset.modeOnly !== mode;
  const again = form.querySelector("[data-repeat-workout]");
  if (again) again.hidden = !mode || !(every?.value || form.hasAttribute("data-occurrence"));
}

function readRepeat(form) {
  const every = form.elements.repeat_every?.value || "";
  if (!every) return {};
  const days = chipValues(form, "repeat_days").map((i) => CODES[Number(i)]);
  const until = form.querySelector('input[name="repeat_ends"]:checked')?.value === "on" ? form.elements.repeat_until.value || null : null;
  return { freq: "WEEKLY", interval: Number(every), byday: days, until };
}

// The values of the sport's fields while the sheet is open, per form (they stay when the
// sport or kind changes and back; board 6).
const STATE = new WeakMap();

// What the sport fields hold, from the form into the sheet's state.
function readSportInputs(form, st) {
  const el = form.elements;
  if (el.distance_pick) st.distancePick = el.distance_pick.value;
  if (el.distance_km) {
    const original = st.otherKm ? parseDecimal(st.otherKm) * 1000 : st.distance_m;
    const metres = fromInput("distance", el.distance_km.value, original);
    st.distanceAsk = inputQuestion("distance", el.distance_km.value);
    st.otherKm = metres === null ? "" : String(metres / 1000);
  }
  if (el.elevation_m) st.elevation_m = fromInput("elevation", el.elevation_m.value, parseDecimal(st.elevation_m)) ?? "";
  if (el.water) st.water = el.water.value;
  if (el.goal_time) st.goal_time = el.goal_time.value;
  readLegs(form, st);
}

// The sport's fields in the race API's shape: a race's distance, climb and water, or its
// format and legs; a brick's legs. Fields the sport has not are sent empty (dropped).
function sportValues(form, race) {
  const st = STATE.get(form);
  const sport = form.elements.sport?.value || "";
  if (!st) return { values: {} };
  readSportInputs(form, st);
  if (sport === "multisport") {
    const { legs, problem } = legsForSave(st);
    if (problem) return { problem };
    const values = { legs: legs.length ? legs : "" };
    return { values: race ? { ...values, format: st.format || "other", distance_km: "", elevation_m: "", water: "" } : values };
  }
  if (!race) return { values: { legs: "" } };
  const rules = st.kb?.sports?.[sport] || {};
  const pick = st.distancePick || "";
  const distance = pick === "other" ? st.otherKm || "" : pick ? String(Number(pick) / 1000) : st.distance_m != null && !rules.presets_m?.length ? String(st.distance_m / 1000) : "";
  if (distance && !(parseDecimal(distance) > 0)) return { problem: st.distanceAsk || t("Give the distance as a number.") };
  if (rules.elevation && Number.isNaN(st.elevation_m)) return { problem: t("Enter a number.") };
  return { values: { distance_km: distance, elevation_m: rules.elevation ? String(st.elevation_m ?? "") : "", water: rules.water ? st.water || "pool" : "", format: "", legs: "" } };
}

// The form's values in the race API's shape, or a problem to show.
function read(form, item) {
  const race = form.dataset.race === "1";
  const v = { kind: race ? "race" : form.elements.kind?.value || item.kind || "other" };
  for (const key of ["name", "location", "url", "notes"]) v[key] = (form.elements[key]?.value ?? item[key] ?? "").trim();
  const date = form.elements.date.value;
  const endDay = form.elements.end_day.value || date;
  v.date = date;
  if (!v.name && v.kind === "unavailable") v.name = t("Not available");
  if (!v.name) return { problem: t("Give it a title.") };
  if (!date) return { problem: t("Choose a date.") };
  if (endDay < date) return { problem: t("The end is before the start.") };
  if (form.elements.all_day.checked) {
    v.start_time = "";
    v.duration_min = "";
    v.end_date = endDay > date ? endDay : "";
  } else {
    const startMin = parseClock(form.elements.start_time.value);
    const endText = form.elements.end_time.value.trim();
    const endMin = endText ? parseClock(endText) : null;
    if (startMin === null) return { problem: t("Choose a start time, or turn on All day.") };
    if (endText && endMin === null) return { problem: t("Write the end time as {example}.", { example: clockOfMinutes(20 * 60) }) };
    v.start_time = clockOf(startMin);
    v.end_date = "";
    if (endMin !== null) {
      const minutes = endMin - startMin + (Date.parse(endDay) - Date.parse(date)) / 60000;
      if (minutes <= 0) return { problem: t("The end is before the start.") };
      if (minutes > 1440) return { problem: t("Longer than a day? Turn on All day.") };
      v.duration_min = minutes;
    } else v.duration_min = "";
  }
  v.load = !race && LOAD_KINDS.includes(v.kind) ? form.elements.load?.value ?? "" : "";
  const sport = form.elements.sport?.value || "";
  const fields = sportValues(form, race);
  if (fields.problem) return { problem: fields.problem };
  if (race) {
    Object.assign(v, fields.values);
    v.sport = sport;
    if (!v.sport) return { problem: t("Choose a sport.") };
    v.priority = form.querySelector('input[name="priority"]:checked')?.value || "";
    v.goal_time = form.elements.goal_time.value.trim();
    if (v.goal_time && !/^\d{1,3}:[0-5]\d:[0-5]\d$/.test(v.goal_time)) return { problem: t("Hours, minutes and seconds, for example 3:30:00.") };
    return { values: v };
  }
  if (form.dataset.repeatTouched) {
    v.repeat = readRepeat(form);
    if (v.repeat.byday && !v.repeat.byday.length) return { problem: t("Pick at least one day.") };
    if (v.repeat.byday) v.end_date = "";
  }
  const mode = form.dataset.workoutMode;
  if (form.dataset.workoutRemoved) v.session = {};
  else if (mode) {
    const minutes = Number(form.elements.session_minutes.value);
    if (!(minutes >= 5)) return { problem: t("Give the workout its minutes.") };
    if (mode === "build" && !form.elements.workout_what.value.trim()) return { problem: t("Say in one line what the workout is.") };
    if (mode === "library" && !form.elements.template_id.value) return { problem: t("Pick a ready workout.") };
    v.session = { sport, duration_min: minutes };
  }
  const counts = form.elements.counts_hours;
  if (counts && item.session && !form.dataset.workoutRemoved && counts.checked !== (item.counts_toward_hours !== false)) {
    const { sport: own, duration_min } = item.session;
    v.session = { sport: sport || own, duration_min, ...v.session, counts_toward_hours: counts.checked };
  }
  if (hasSport(v.kind)) {
    v.sport = sport;
    v.legs = fields.values.legs ?? "";
  } else {
    // A kind without a sport: what the sport row held is dropped on save (board 6).
    v.sport = "";
    v.legs = "";
    v.session = {};
  }
  return { values: v };
}

/** Open the sheet. `id`: an existing race or item (one date of a repeating one as
 * `<series>@<date>`); else a new one on `date`, starting at `time` ("HH:MM") when given (`race` true: a race to start with, and the
 * type fixed when `fixedType`). `draft`: a plan draft of a race to open instead (its values;
 * saving it removes the draft). `fill`: fields that open with other values than are stored, for
 * the athlete to look at and save. `quiet`: the page shows by itself what was saved (the plan
 * form lists the race), so there is no notice with an Undo. `opener` gets the focus back. `done()` runs after a save or
 * delete, when the page should draw itself again and show the notice (`mountNotice`). */
export async function openItemSheet({ id = null, date = null, time = null, race = false, kind = null, fixedType = false, draft = null, useWorkout = null, fill = null, opener = null, done = () => {}, restore = null, quiet = false } = {}) {
  // One sheet at a time: an open one closes first, or asks when it holds unsaved input.
  const already = document.querySelector("dialog.item-sheet[open]");
  if (already && !already.leave?.()) return;
  // A workout of the plan (#424 phase d2): the same sheet with its calendar and workout
  // part (plan_item.js); one an item carries opens that item.
  if (id && id.startsWith(PLAN_PREFIX)) {
    let found;
    try {
      found = (await get(`calendar-items/${encodeURIComponent(id)}`)).data;
    } catch {
      say(esc(t("This item is no longer there.")));
      await done();
      return;
    }
    if (found.owner) {
      if (restore) dropUnsaved(UNSAVED); // it opens another sheet now, with other fields
      return openItemSheet({ id: found.owner, opener, done });
    }
    if (document.querySelector("dialog.item-sheet[open]")) return;
    openPlanSheet(found, {
      opener,
      done,
      say,
      restore: restore?.plan,
      keep: (plan) => keepUnsaved(UNSAVED, { opened: { id, from: location.hash }, plan }),
      forget: () => dropUnsaved(UNSAVED),
    });
    return;
  }
  const listsNow = await loadLists();
  let item;
  if (id) {
    try {
      item = (await get(`races/${encodeURIComponent(id)}`)).data;
    } catch {
      say(esc(t("This item is no longer there.")));
      await done();
      return;
    }
  } else item = { date: date || isoToday(), kind: race ? "race" : kind || "workout", fixedType, ...(useWorkout?.sport ? { sport: useWorkout.sport } : {}) };
  if (fill) item = filled(item, fill); // proposed, on the screen to look at; Save stores it
  if (draft) {
    const { distance_km: km, ...rest } = draft.values;
    item = { ...item, ...rest, id: draft.raceId || item.id };
    if (km !== undefined) item.distance_m = km === "" ? null : parseDecimal(km) * 1000;
  }
  const isNew = !item.id;
  const isRace = (item.kind || "other") === "race";
  if (isNew && !draft) {
    // A tap on an empty hour of the Day view (#466) brings its time; else the next hour.
    const hour = Math.min(22, new Date().getHours() + 1);
    item.start_time = time || clockOf(hour * 60);
    item.duration_min = 60;
  }
  const fromSource = Boolean(item.runsynergy);
  // A new one starts with the sport used last, "suggested" until one is picked (board 1).
  const suggested = isNew && !item.sport;
  if (suggested) item.sport = suggestedSport(isRace);
  const kb = listsNow.race_formats || {};
  // Two quick opens: the first one stays, never two sheets at once.
  if (document.querySelector("dialog.item-sheet[open]")) return;
  // On a wide screen the sheet is a side panel that leaves the calendar usable (board 7); on
  // a phone a full-screen modal sheet.
  const panel = sidePanelFits();
  const dialog = document.createElement("dialog");
  dialog.className = panel ? "item-sheet item-panel" : "item-sheet";
  dialog.setAttribute("aria-labelledby", "item-sheet-title");
  // A coming race or event of your own: talk the plan over with the AI coach (greyed without one).
  const pageMeta = (await loadMeta().catch(() => null))?.data;
  const talk = isNew || draft ? "" : raceTalkButtonHtml(item, pageMeta);
  dialog.innerHTML = sheetHtml(item, { isNew, race: isRace, fromSource, suggested, talk });
  document.body.append(dialog);
  const form = dialog.querySelector("form");
  bindLibraryBoxes(form);
  form.dataset.race = isRace ? "1" : "";
  if (item.session) form.dataset.hasSession = "1";
  const st = {
    kb,
    sport: item.sport || "",
    suggested,
    distance_m: isNum(item.distance_m) ? item.distance_m : null,
    elevation_m: item.elevation_m ?? "",
    water: item.water || "",
    format: item.format || "",
    legs: (item.legs || []).map((l) => ({ ...l })),
    goal_time: item.goal_time || "",
  };
  st.standard = st.legs.length ? standardOf(kb, st.format, st.legs) || "custom" : "";
  if (restore?.sport) Object.assign(st, restore.sport, { kb });
  STATE.set(form, st);
  let dirty = false;
  // Sport state keeps canonical units, including drafts made with another region.
  const restoredFields = restore?.snapshot?.filter(([name]) => !["distance_km", "elevation_m"].includes(name));
  if (restore?.snapshot) {
    fillForm(form, restoredFields);
    if (restore.repeatTouched) form.dataset.repeatTouched = "1";
    if (restore.endTouched) form.dataset.endTouched = "1";
    dirty = true;
  }
  let kindNow = isRace ? "race" : item.kind || "other";
  // The fields the sport decides, drawn again when the sport, format or legs change.
  // The typed values go into `st` first, unless the caller has read them and changed the legs
  // since: the fields still on the screen are then those of the legs before.
  const drawSport = ({ read = true } = {}) => {
    const race = form.dataset.race === "1";
    if (read) readSportInputs(form, st);
    st.sport = form.elements.sport?.value || "";
    const box = form.querySelector("[data-sport-fields]");
    box.innerHTML = fromSource ? "" : raceSportHtml(st, kb, { race });
    const slot = form.querySelector("[data-leg-goals-slot]");
    if (slot) slot.innerHTML = race && st.sport === "multisport" ? legGoalsHtml(st) : "";
    workoutSportLine();
    sync(form);
  };
  // The workout's sport is the item's (board 2): one line says so; the library shows only it.
  const workoutSportLine = () => {
    const line = form.querySelector("[data-workout-sport]");
    if (!line) return;
    const name = sportName(form.elements.sport?.value || "run");
    line.textContent = form.dataset.workoutMode === "library"
      ? t("You only see workouts for {sport}. For another sport, change the item's sport first.", { sport: name })
      : t("The workout's sport is the item's: {sport}.", { sport: name });
  };
  drawSport();
  // What you type stays in this tab until you save or close, and comes back after a reload.
  const opened = { id: item.id || null, date: item.date, race: isRace, kind: isNew ? item.kind : null, fixedType: Boolean(fixedType), draft, from: location.hash };
  const remember = () => {
    dirty = true;
    markDirty(UNSAVED);
    readSportInputs(form, st);
    const { kb: _kb, ...sport } = st;
    keepUnsaved(UNSAVED, { opened, snapshot: snapshotOf(form), repeatTouched: Boolean(form.dataset.repeatTouched), endTouched: Boolean(form.dataset.endTouched), workoutMode: form.dataset.workoutMode || "", sport });
  };
  // Gone at once, not in the dialog's close event: that event comes in a later task, at
  // times after the next sheet has opened, and its focus move would pull focus out of it.
  let gone = false;
  const cleanup = () => {
    if (gone) return;
    gone = true;
    dialog.remove();
    if (document.querySelector("dialog.item-sheet[open]")) return; // another sheet keeps the focus
    document.body.classList.remove("item-panel-open");
    if (opener?.isConnected) opener.focus();
  };
  const close = () => {
    dropUnsaved(UNSAVED);
    dialog.close();
    cleanup();
  };
  const leaveBox = form.querySelector("[data-item-leave]");
  // ✕ or Escape: closes at once, or asks first when it holds unsaved input. True: closed.
  dialog.leave = () => {
    if (!dirty) {
      close();
      return true;
    }
    leaveBox.hidden = false;
    leaveBox.querySelector("[data-item-leave-no]").focus();
    return false;
  };
  dialog.addEventListener("cancel", (event) => {
    event.preventDefault();
    dialog.leave();
  });
  dialog.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || dialog.matches(":modal") || event.target.tagName === "SELECT") return;
    event.preventDefault();
    dialog.leave();
  });
  dialog.addEventListener("close", cleanup); // closed some other way (the page drawn again)
  if (panel) {
    // Below the sticky header, whose buttons stay usable beside the panel.
    const head = document.querySelector("header.top");
    document.documentElement.style.setProperty("--item-panel-top", `${head ? head.offsetHeight : 0}px`);
    dialog.show();
    document.body.classList.add("item-panel-open");
  } else dialog.showModal();
  if (!fromSource) form.elements.name.focus();
  else dialog.querySelector("[data-item-close]").focus();

  const fail = (text) => {
    const box = form.querySelector("[data-item-error]");
    box.textContent = text;
    box.hidden = !text;
    if (!text) return;
    // The sheet is longer than the screen: the refusal comes into view and gets the focus.
    box.focus({ preventScroll: true });
    box.scrollIntoView({ block: "center" });
  };
  // A saved item's end was chosen before, and a stored end date too: those stay as they are.
  if (!isNew || (item.end_date && item.end_date !== item.date)) form.dataset.endTouched = "1";
  const moveEnd = () => {
    const allDay = form.elements.all_day.checked;
    const start = allDay ? null : parseClock(form.elements.start_time.value);
    if (!allDay && start === null) return; // no time yet: Save says so
    const end = endFor(form.elements.date.value, start, item.duration_min);
    if (!end) return;
    const put = (name, value) => {
      if (form.elements[name].value !== value) form.elements[name].value = value;
    };
    put("end_day", end.day);
    if (end.time) put("end_time", clockOfMinutes(toMinutes(end.time)));
    sync(form);
  };
  const changedSome = () => {
    if (fromSource) form.querySelector(".item-ok").disabled = false;
    fail("");
  };

  const setsEnd = (name) => name === "end_time" || name === "end_day";
  form.addEventListener("input", (event) => {
    if (setsEnd(event.target.name)) form.dataset.endTouched = "1";
    // While the start is typed, not when it is left: the next field may be the end.
    if (event.target.name === "start_time" && !form.dataset.endTouched) moveEnd();
    changedSome();
    remember();
  });
  form.addEventListener("change", (event) => {
    const name = event.target.name;
    if (name === "sport" && !fromSource) return onSport(event.target.value);
    if (name === "kind") onKind(event.target.value);
    if (name === "item_type") onType();
    if (name === "race_format") onFormat(event.target.value);
    if (name === "race_standard") onStandard(event.target.value);
    if (name === "distance_pick" || name === "water") {
      readSportInputs(form, st);
      const other = form.querySelector("[data-distance-other]");
      if (other) other.hidden = form.elements.distance_pick?.value !== "other";
      if (!other?.hidden && name === "distance_pick") form.elements.distance_km?.focus();
    }
    if ((name === "distance_pick" || name === "distance_km") && form.elements.goal_time) {
      readSportInputs(form, st);
      const metres = st.distancePick === "other" ? parseDecimal(st.otherKm || "") * 1000 : Number(st.distancePick);
      form.elements.goal_time.value = goalFor(item, metres, form.elements.goal_time.value.trim());
      st.goal_time = form.elements.goal_time.value;
    }
    if (event.target.matches("[data-leg-distance]")) {
      readLegs(form, st);
      if (Number.isNaN(st.legs[event.target.dataset.legDistance]?.distance_m)) return;
      if (st.standard !== "custom") st.standard = standardOf(kb, st.format, st.legs) || "";
      drawSport();
      form.querySelector(`[data-leg-distance="${event.target.dataset.legDistance}"]`)?.focus();
    }
    if (event.target.matches("[data-leg-goal]") || name === "goal_time") {
      readSportInputs(form, st);
      const hint = form.querySelector("[data-leg-goal-hint]");
      if (hint) {
        const fresh = document.createElement("div");
        fresh.innerHTML = legGoalsHtml(st);
        hint.textContent = fresh.querySelector("[data-leg-goal-hint]")?.textContent || "";
      }
    }
    if (event.target.closest("[data-repeat-more]") || name === "repeat_every") form.dataset.repeatTouched = "1";
    if (setsEnd(name)) form.dataset.endTouched = "1";
    if (!form.dataset.endTouched && ["start_time", "date", "all_day"].includes(name)) moveEnd();
    if (event.target.name === "date" && form.elements.end_day.value < form.elements.date.value) form.elements.end_day.value = form.elements.date.value;
    changedSome();
    sync(form);
    remember();
  });

  async function chooseMode(mode) {
    form.dataset.workoutMode = mode;
    form.querySelector("[data-workout-choose]").hidden = true;
    form.querySelector("[data-workout-add]").setAttribute("aria-expanded", "false");
    form.querySelector("[data-workout-more]").hidden = false;
    form.querySelector("[data-workout-shown]").textContent = t({ build: "Build it now", library: "Pick from the library", coach: "Let the AI coach make it" }[mode]);
    sync(form);
    changedSome();
    remember();
    if (mode === "library") {
      const select = form.elements.template_id;
      await fillLibrary();
      select.focus();
    } else form.elements.session_minutes.focus();
  }

  // The ready workouts of the item's sport only (board 2).
  async function fillLibrary() {
    const select = form.elements.template_id;
    const sport = form.elements.sport?.value || "run";
    const found = (await loadLibrary()).filter((w) => templateFits(w.sport, sport));
    select.innerHTML = options([["", found.length ? t("Choose…") : t("No ready workouts for {sport}", { sport: sportName(sport) })], ...found.map((w) => [w.id, w.own ? `${w.name} (${t("own")})` : w.name])], "");
    workoutSportLine();
  }

  // One short question in the sheet, its safe choice first (boards 2 and 6).
  const askBox = form.querySelector("[data-sport-ask]");
  let answers = {};
  function ask(text, choices) {
    askBox.querySelector("[data-ask-text]").textContent = text;
    answers = Object.fromEntries(choices.map((c, i) => [String(i), c.then]));
    askBox.querySelector("[data-ask-choices]").innerHTML = choices.map((c, i) => `<button class="btn${i ? "" : " primary"}" type="button" data-ask="${i}">${esc(c.label)}</button>`).join("");
    askBox.hidden = false;
    askBox.querySelector("button").focus();
  }
  function answer(key) {
    askBox.hidden = true;
    const then = answers[key];
    answers = {};
    then?.();
  }
  // A line with Undo after a change of sport (board 2).
  let undoSport = null;
  function said(text) {
    const box = form.querySelector("[data-kind-said]");
    box.innerHTML = `${esc(text)}${undoSport ? ` <button class="btn small" type="button" data-sport-undo>${esc(t("Undo"))}</button>` : ""}`;
  }
  const linkedWorkout = () => (form.dataset.hasSession && !form.dataset.workoutRemoved) || form.dataset.workoutMode;
  const workoutName = () => (form.dataset.workoutMode ? form.querySelector("[data-workout-shown]").textContent : sessionText(item.session));

  function setSport(next, { dropLegs = false } = {}) {
    readSportInputs(form, st);
    form.elements.sport.value = next;
    st.sport = next;
    if (st.suggested) {
      st.suggested = false;
      form.querySelector("[data-sport-hint]")?.setAttribute("hidden", "");
    }
    if (dropLegs) Object.assign(st, { legs: [], format: "", standard: "" });
    if (next === "multisport" && !st.legs.length && form.dataset.race !== "1") st.legs = [{ sport: "ride", distance_m: null }, { sport: "run", distance_m: null }];
    redrawSportChips(form, { race: form.dataset.race === "1", seventh: next });
    drawSport({ read: false });
    if (form.dataset.workoutMode === "library") fillLibrary();
    form.querySelector(`[data-group="sport"] [data-radio="${next}"]`)?.focus();
    changedSome();
    remember();
  }

  function onSport(next) {
    const prev = st.sport;
    if (next === prev) return;
    form.elements.sport.value = prev; // nothing changes before the question is answered
    syncGroups(form);
    const race = form.dataset.race === "1";
    const keep = { label: t("Change nothing, keep {sport}", { sport: sportName(prev) }), then: () => form.querySelector(`[data-group="sport"] [data-radio="${prev}"]`)?.focus() };
    const before = { sport: prev, st: structuredClone({ ...st, kb: null }), removed: form.dataset.workoutRemoved || "", mode: form.dataset.workoutMode || "", shown: form.querySelector("[data-workout-shown]")?.textContent };
    const done = (text) => {
      undoSport = before;
      said(text);
    };
    if (race && prev === "multisport" && st.legs.length) {
      return ask(t("Switch to {sport}? The legs of this race are dropped.", { sport: sportName(next) }), [
        keep,
        { label: t("Switch to {sport} and drop the legs", { sport: sportName(next) }), then: () => (setSport(next, { dropLegs: true }), done(t("Sport changed to {sport}.", { sport: sportName(next) }))) },
      ]);
    }
    if (!race && linkedWorkout()) {
      return ask(t('The workout "{workout}" belongs to {old}. What do you want to do with the sport {sport}?', { workout: workoutName(), old: sportName(prev), sport: sportName(next) }), [
        keep,
        {
          label: t("Unlink the workout and choose {sport}", { sport: sportName(next) }),
          then: () => {
            unlinkWorkout();
            setSport(next);
            done(t("Sport changed to {sport}; the workout is unlinked and stays in the library.", { sport: sportName(next) }));
          },
        },
        {
          label: t("Let the AI coach make a workout for {sport}", { sport: sportName(next) }),
          then: async () => {
            setSport(next);
            await chooseMode("coach");
            done(t("Sport changed to {sport}. The AI coach keeps the length and the aim; you can still change the result.", { sport: sportName(next) }));
          },
        },
      ]);
    }
    setSport(next);
  }

  function unlinkWorkout() {
    form.dataset.workoutRemoved = "1";
    delete form.dataset.workoutMode;
    form.querySelector("[data-workout-shown]").textContent = t("None");
    form.querySelector("[data-workout-remove]")?.closest(".item-row").remove();
    const library = form.querySelector("[data-library-box]");
    if (library) library.hidden = true;
    form.querySelector("[data-workout-more]").hidden = true;
  }

  function undoSportChange() {
    const b = undoSport;
    if (!b) return;
    undoSport = null;
    Object.assign(st, b.st, { kb });
    form.elements.sport.value = b.sport;
    if (b.removed) form.dataset.workoutRemoved = b.removed;
    else delete form.dataset.workoutRemoved;
    const library = form.querySelector("[data-library-box]");
    if (library) library.hidden = Boolean(b.removed);
    if (b.mode) form.dataset.workoutMode = b.mode;
    else delete form.dataset.workoutMode;
    form.querySelector("[data-workout-shown]").textContent = b.shown;
    form.querySelector("[data-workout-more]").hidden = !b.mode;
    redrawSportChips(form, { race: form.dataset.race === "1" });
    drawSport({ read: false });
    said(t("Sport is {sport} again.", { sport: sportName(b.sport) }));
    form.querySelector(`[data-group="sport"] [data-radio="${b.sport}"]`)?.focus();
  }

  // A kind without a sport hides the sport and the workout (board 6); with a workout
  // linked, one question first.
  function onKind(next) {
    const prev = kindNow;
    if (hasSport(prev) && !hasSport(next) && linkedWorkout()) {
      form.elements.kind.value = prev;
      sync(form);
      ask(t('"{kind}" has no workout. What do we do with "{workout}"?', { kind: kindLabel(next), workout: workoutName() }), [
        { label: t("Change nothing, keep {kind}", { kind: kindLabel(prev) }), then: () => form.elements.kind.focus() },
        {
          label: t("Unlink the workout and change the kind"),
          then: () => {
            unlinkWorkout();
            form.elements.kind.value = next;
            onKind(next);
            sync(form);
            form.elements.kind.focus();
          },
        },
      ]);
      return;
    }
    kindNow = next;
    const box = form.querySelector("[data-kind-said]");
    undoSport = null;
    if (hasSport(prev) && !hasSport(next)) box.textContent = t("Sport and Workout are hidden for this kind. Switch back and they are there again.");
    else box.textContent = "";
  }

  // A new one switched between item and race: a race has no strength or yoga.
  function onType() {
    const race = form.elements.item_type?.value === "race";
    form.dataset.race = race ? "1" : "";
    if (race && ["strength", "yoga"].includes(form.elements.sport.value)) form.elements.sport.value = suggestedSport(true);
    redrawSportChips(form, { race, suggested: st.suggested });
    drawSport();
  }

  function onFormat(format) {
    readSportInputs(form, st);
    st.format = format;
    const standards = Object.keys(kb.formats?.[format]?.standards || {});
    st.standard = standards.includes("olympic") ? "olympic" : standards[0] || "";
    st.legs = legsOf(kb, format, st.standard) || st.legs;
    st.editLegs = false;
    drawSport({ read: false });
    form.querySelector('[data-group="race_format"] [aria-checked="true"]')?.focus();
  }

  function onStandard(standard) {
    readSportInputs(form, st);
    st.standard = standard;
    st.legs = legsOf(kb, st.format, standard) || st.legs;
    if (standard === "custom") st.editLegs = true;
    drawSport({ read: false });
    form.querySelector('[data-group="race_standard"] [aria-checked="true"]')?.focus();
  }

  // The legs: move, remove (with Undo), add; Alt+↑/↓ on a wide screen moves the leg in focus.
  let removedLeg = null;
  function legsChanged(focus) {
    st.standard = st.standard === "custom" ? "custom" : standardOf(kb, st.format, st.legs) || "";
    drawSport({ read: false });
    changedSome();
    remember();
    if (focus) form.querySelector(focus)?.focus();
  }
  function moveLeg(i, by) {
    readSportInputs(form, st);
    const j = i + by;
    if (j < 0 || j >= st.legs.length) return;
    [st.legs[i], st.legs[j]] = [st.legs[j], st.legs[i]];
    legsChanged(`[data-leg="${j}"] [data-leg-${by < 0 ? "up" : "down"}="${j}"]:not(:disabled), [data-leg="${j}"]`);
    said(t("{leg} is now number {n}.", { leg: legName(st.legs, j), n: j + 1 }));
  }

  function askScope(deleting) {
    const box = form.querySelector("[data-item-scope]");
    form.dataset.scopeFor = deleting ? "delete" : "save";
    box.querySelector("[data-scope-text]").textContent = deleting
      ? t("This is a repeating item. What do you want to delete?")
      : t("This is a repeating item. What do you want to change?");
    box.hidden = false;
    box.querySelector("[data-scope-pick]").focus();
  }

  async function finish(said, saved, auditId) {
    if (draft?.id) await post(`plan/drafts/${encodeURIComponent(draft.id)}/delete`).catch(() => {});
    const undo = auditId ? ` <button class="btn small" type="button" data-item-undo="${esc(String(auditId))}"${item.id || !saved ? "" : " data-item-added=\"1\""}>${esc(t("Undo"))}</button>` : "";
    let html = `${esc(said)}${undo}`;
    if (saved && ADJUST_KINDS.includes(saved.kind)) {
      adjustItems.set(saved.id, saved);
      html += ` <span class="race-adjust">${esc(adjustLine(saved))} <button class="btn small" type="button" data-item-adjust="${esc(saved.id)}">${esc(t("Let the AI coach adjust it"))}</button></span>`;
    }
    if (!quiet) say(html);
    close();
    await done();
  }

  async function save(scope = null) {
    const { values, problem } = read(form, item);
    if (problem) return fail(problem);
    if (form.hasAttribute("data-occurrence") && !scope) return askScope(false);
    const body = fromSource ? { notes: values.notes, ...(values.session ? { session: values.session } : {}) } : { ...values };
    const mode = form.dataset.workoutMode;
    const repeating = Boolean(values.repeat?.byday?.length);
    const workoutOnce = mode && repeating && !form.elements.repeat_workout.checked;
    if (workoutOnce) delete body.session; // the series without it; its first date gets it below
    if (scope) body.scope = scope;
    let reply;
    try {
      reply = await post(item.id ? `races/${encodeURIComponent(item.id)}` : "races", body);
    } catch (error) {
      return fail(problem || serverProblem(error));
    }
    const saved = reply.data.race || {};
    rememberSport(saved.kind === "race", saved.sport);
    let said = t("Saved: {name}.", { name: saved.name || values.name });
    if (mode && saved.id) said = await addWorkout(saved, values, { mode, workoutOnce, said });
    await finish(said, saved, reply.data.audit_id);
  }

  // The workout after the item is saved: on its own date (the first date of a repeating one).
  async function addWorkout(saved, values, { mode, workoutOnce, said }) {
    let target = isOccurrence(saved.id) || !saved.repeat ? saved.id : `${saved.id}@${values.date}`;
    try {
      if (workoutOnce) {
        const one = await post(`races/${encodeURIComponent(`${saved.id}@${values.date}`)}`, { session: values.session, scope: "one" });
        target = one.data.race?.id || target;
      }
      if (mode === "coach") {
        await askCoach({ ...saved, id: target, date: values.date, session: values.session }, null, askCoachText);
        return said;
      }
      const body = mode === "library"
        ? { template_id: form.elements.template_id.value, lang: language(), sport: values.session.sport }
        : { sport: values.session.sport, duration_min: values.session.duration_min, description: form.elements.workout_what.value.trim() };
      await post(`races/${encodeURIComponent(target)}/workout`, body);
      return `${said} ${t("Its workout goes to your watch with the plan.")}`;
    } catch (error) {
      return `${said} ${t("The workout was not made: {why}", { why: serverProblem(error) })}`;
    }
  }

  // The linked workout's name and steps, saved on their own (explicit Save): the same path
  // as "Make one", which rewrites the linked session in place and keeps its link.
  async function saveLinkedWorkout(button) {
    const box = form.querySelector("[data-workout-editor]");
    const said = box.querySelector("[data-wedit-said]");
    const description = box.querySelector("[data-wedit-steps]").value;
    const name = box.querySelector("[data-wedit-name]").value.trim();
    const show = (text, bad = false) => {
      said.textContent = text;
      said.hidden = !text;
      said.setAttribute("role", bad ? "alert" : "status");
    };
    if (!description.trim()) return show(t("The workout needs its steps."), true);
    button.disabled = true;
    try {
      await post(`races/${encodeURIComponent(item.id)}/workout`, { name, description });
      const fresh = (await get(`races/${encodeURIComponent(item.id)}`)).data.session || {};
      form.querySelector("[data-workout-steps]").innerHTML = workoutHtml(fresh.description || description, fresh.sport);
      box.querySelector("[data-wedit-steps]").value = fresh.description || description;
      box.querySelector("[data-wedit-name]").value = fresh.name || name;
      show(t("Workout saved. It goes to your watch with the plan."));
    } catch (error) {
      show(t("The workout was not saved: {why}", { why: serverProblem(error) }), true);
    } finally {
      button.disabled = false;
    }
  }

  async function remove(scope = null) {
    if (isOccurrence(item.id) && !scope) return askScope(true);
    try {
      const reply = await post(`races/${encodeURIComponent(item.id)}/delete${scope ? `?scope=${encodeURIComponent(scope)}` : ""}`, {});
      const gone = reply.data.race || item;
      await finish(t("Deleted: {name}.", { name: gone.name || item.name }), gone.kind === "race" ? gone : null, reply.data.audit_id);
    } catch (error) {
      fail(serverProblem(error));
    }
  }

  // The session the plan made of this moment, skipped as every session of the plan is.
  async function skipWorkout(button) {
    const { session_id: sessionId, name } = item.session;
    button.disabled = true;
    try {
      await post("plan/session/skip", { session_id: sessionId });
    } catch (error) {
      button.disabled = false;
      return fail(t("Not saved: {error}", { error: t(error.message) }));
    }
    say(`${esc(t("Skipped: {name}. It leaves your plan and linked services.", { name: name || item.name }))} <button class="btn small" type="button" data-plan-put-back="${esc(sessionId)}">${esc(t("Put back"))}</button>`);
    close();
    await done();
  }

  // The same list as Training → Workouts (#443): the link leaves the sheet without dropping
  // what was typed, which the calendar offers back (as after a reload).
  dialog.addEventListener("click", (event) => {
    if (!event.target.closest("a[data-open-library]")) return;
    event.preventDefault();
    const sport = form.elements.sport?.value || "";
    dialog.close();
    cleanup();
    location.hash = `#/workouts?sport=${encodeURIComponent(sport)}`;
  });
  dialog.addEventListener("click", async (event) => {
    if (event.target === dialog) return; // the backdrop: nothing, ✕ closes
    if (event.target.closest("[data-chips]") && toggleChip(event, (text) => fail(text))) {
      form.dataset.repeatTouched = "1";
      changedSome();
      return;
    }
    if (pickRadio(event)) return;
    const button = event.target.closest("button");
    if (!button) return;
    if (await sportClick(button)) return;
    if (button.matches("[data-race-talk]")) {
      if (dirty) {
        dialog.leave();
        return;
      }
      button.disabled = true;
      try {
        const { askChat } = await import("./chat.js");
        close();
        await askChat(opener, raceChatRequest(item));
      } finally {
        button.disabled = false;
      }
    } else if (button.matches("[data-item-close]")) dialog.leave();
    else if (button.matches("[data-item-leave-yes]")) close();
    else if (button.matches("[data-item-leave-no]")) {
      leaveBox.hidden = true;
      (form.elements.name || dialog.querySelector("[data-item-close]")).focus();
    }
    else if (button.matches("[data-item-delete]")) await remove();
    else if (button.matches("[data-workout-edit]")) {
      const box = form.querySelector("[data-workout-editor]");
      box.hidden = !box.hidden;
      button.setAttribute("aria-expanded", String(!box.hidden));
      if (!box.hidden) box.querySelector("[data-wedit-name]").focus();
    } else if (button.matches("[data-wedit-cancel]")) {
      const box = form.querySelector("[data-workout-editor]");
      box.hidden = true;
      const opener = form.querySelector("[data-workout-edit]");
      opener.setAttribute("aria-expanded", "false");
      opener.focus();
    } else if (button.matches("[data-wedit-save]")) await saveLinkedWorkout(button);
    else if (button.matches("[data-workout-add]")) {
      const box = form.querySelector("[data-workout-choose]");
      box.hidden = !box.hidden;
      form.dataset.chooseClosed = box.hidden ? "1" : "";
      button.setAttribute("aria-expanded", String(!box.hidden));
      if (!box.hidden) box.querySelector("button").focus();
    } else if (button.dataset.workoutMode) await chooseMode(button.dataset.workoutMode);
    else if (button.matches("[data-workout-skip], [data-workout-skip-no]")) {
      const open = button.matches("[data-workout-skip]");
      const opener = form.querySelector("[data-workout-skip]");
      form.querySelector("[data-workout-skip-ask]").hidden = !open;
      opener.setAttribute("aria-expanded", String(open));
      (open ? form.querySelector("[data-workout-skip-no]") : opener).focus();
    } else if (button.matches("[data-workout-skip-yes]")) await skipWorkout(button);
    else if (button.matches("[data-workout-remove]")) {
      unlinkWorkout();
      changedSome();
      form.querySelector("[data-workout-add]").focus();
    } else if (button.dataset.scopePick !== undefined) {
      const box = form.querySelector("[data-item-scope]");
      box.hidden = true;
      const scope = button.dataset.scopePick;
      const deleting = form.dataset.scopeFor === "delete";
      if (!scope) {
        (deleting ? form.querySelector("[data-item-delete]") : form.querySelector(".item-ok"))?.focus();
        return;
      }
      if (deleting) await remove(scope);
      else await save(scope);
    }
  });
  // The sport's own buttons: More…, a sport from the full list, the question's answers,
  // Undo, and the legs. True when the click was one of them.
  async function sportClick(button) {
    const d = button.dataset;
    if (d.sportMore !== undefined) {
      const all = form.querySelector("[data-sport-all]");
      all.hidden = !all.hidden;
      button.setAttribute("aria-expanded", String(!all.hidden));
      if (!all.hidden) all.querySelector("button:not([hidden])")?.focus();
    } else if (d.sportPick) {
      form.querySelector("[data-sport-all]").hidden = true;
      form.elements.sport.value = st.sport;
      onSport(d.sportPick);
    } else if (d.ask !== undefined) answer(d.ask);
    else if (button.matches("[data-sport-undo]")) undoSportChange();
    else if (d.legUp || d.legDown) moveLeg(Number(d.legUp ?? d.legDown), d.legUp ? -1 : 1);
    else if (d.legRemove) {
      readSportInputs(form, st);
      const i = Number(d.legRemove);
      const name = legName(st.legs, i);
      removedLeg = { at: i, leg: st.legs[i], standard: st.standard };
      st.legs.splice(i, 1);
      legsChanged(`[data-leg="${Math.min(i, st.legs.length - 1)}"]`);
      const box = form.querySelector("[data-kind-said]");
      box.innerHTML = `${esc(t("Removed: {leg}.", { leg: name }))} <button class="btn small" type="button" data-leg-undo>${esc(t("Undo"))}</button>`;
    } else if (button.matches("[data-leg-undo]")) {
      if (removedLeg) {
        readSportInputs(form, st);
        st.legs.splice(removedLeg.at, 0, removedLeg.leg);
        st.standard = removedLeg.standard;
        const at = removedLeg.at;
        removedLeg = null;
        legsChanged(`[data-leg="${at}"]`);
        form.querySelector("[data-kind-said]").textContent = "";
      }
    } else if (button.matches("[data-leg-add]")) {
      const box = form.querySelector("[data-leg-choices]");
      box.hidden = !box.hidden;
      button.setAttribute("aria-expanded", String(!box.hidden));
      if (!box.hidden) box.querySelector("button")?.focus();
    } else if (d.legNew) {
      readSportInputs(form, st);
      st.legs.push({ sport: d.legNew, distance_m: null, goal_time: null });
      st.editLegs = true;
      legsChanged(`[data-leg="${st.legs.length - 1}"] input, [data-leg="${st.legs.length - 1}"]`);
    } else if (button.matches("[data-legs-edit]")) {
      readSportInputs(form, st);
      st.editLegs = !(st.editLegs || false);
      drawSport();
      form.querySelector("[data-legs-edit]")?.focus();
    } else return false;
    return true;
  }
  dialog.addEventListener("keydown", (event) => {
    if (pickRadio(event)) return;
    // Alt+↑/↓ with the focus in a leg moves it (board 5).
    const leg = event.target.closest?.("[data-leg]");
    if (leg && event.altKey && (event.key === "ArrowUp" || event.key === "ArrowDown")) {
      event.preventDefault();
      moveLeg(Number(leg.dataset.leg), event.key === "ArrowUp" ? -1 : 1);
    }
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    await save();
  });
  if (restore?.workoutMode) {
    await chooseMode(restore.workoutMode);
    fillForm(form, restoredFields);
    sync(form);
  }
  // From the workout library (#443): "Use on a date" opens the sheet with this workout chosen.
  if (useWorkout?.id && !restore) {
    await chooseMode("library");
    form.elements.template_id.value = useWorkout.id;
    sync(form);
    form.elements.date.focus();
  }
}

/** After a reload: offer the sheet's unsaved input back at the top of `host` (Restore opens
 * the sheet again with it, Discard drops it), the way every portal form does (#266).
 * `done` as for openItemSheet. `here`: only what was typed on this same page (Today offers
 * nothing that was left in the calendar). */
export function offerKeptItem(host, { here = false, done = () => {}, before = host?.firstChild } = {}) {
  const kept = storedUnsaved(UNSAVED);
  if (here && kept?.opened?.from !== location.hash) return null;
  if (!host || !kept?.opened || document.querySelector("dialog.item-sheet[open]")) return null;
  return offerRestore(host, UNSAVED, {
    before,
    onRestore: () => openItemSheet({ ...kept.opened, restore: kept, done }),
  });
}

function serverProblem(error) {
  if (error?.code === "duplicate") return t("This one is already in your calendar on that day. Change that one instead.");
  if (error?.code === "from_source") return t("This item comes from RunSynergy and is changed there.");
  if (error?.code === "changed_since") return t("This was changed again after that. Undo the later change first.");
  return t(error?.message || "Could not save.");
}

// The items whose AI coach line is showing, for its request.
const adjustItems = new Map();

// The chat with the request written out, not sent.
async function askCoach(item, opener, textOf) {
  const { openChat } = await import("./chat.js");
  await openChat(opener);
  const input = document.getElementById("chat-input");
  if (!input || input.closest("[hidden]")) return; // no AI coach yet: the chat says how to set one up
  input.value = textOf(item);
  input.dispatchEvent(new Event("input", { bubbles: true }));
  input.focus();
  input.setSelectionRange(input.value.length, input.value.length);
}

/** Show the notice of the last save or delete in `el` (a status line), once, with its Undo
 * and the AI coach's offer; `reload()` draws the page again after Undo. */
export function mountNotice(el, { reload }) {
  if (!el) return;
  if (notice) {
    if (notice.page === pageNow()) el.innerHTML = notice.html;
    notice = null;
  }
  if (el.dataset.bound) return;
  el.dataset.bound = "1";
  el.addEventListener("click", async (event) => {
    const button = event.target.closest("button");
    if (!button) return;
    // A plan item's Undo (#424 phase d2): the move back, or the skip put back, both
    // through the plan as every plan change.
    if (button.dataset.planMove || button.dataset.planPutBack) {
      button.disabled = true;
      try {
        if (button.dataset.planMove) await post("plan/session/move", { session_id: button.dataset.planMove, date: button.dataset.planDate });
        else await post("plan/session/put-back", { session_id: button.dataset.planPutBack });
        say(esc(t("Undone. The calendar, intervals.icu and Garmin show it within minutes.")));
      } catch (error) {
        say(esc(t("Not saved: {error}", { error: t(error.message) })));
      }
      await reload();
    } else if (button.dataset.itemUndo) {
      try {
        const reply = await post("races/revert", { audit_id: Number(button.dataset.itemUndo) });
        say(esc(t(button.dataset.itemAdded ? "{name} is taken out again." : "{name} is back.", { name: reply.data.race?.name || "" })));
      } catch (error) {
        say(esc(serverProblem(error)));
      }
      await reload();
    } else if (button.dataset.itemAdjust) {
      const item = adjustItems.get(button.dataset.itemAdjust);
      if (item) await askCoach(item, button, (x) => adjustText(x, kindLabel(x.kind)));
    }
  });
}

/** For a page that offers the sheet: say something in the next notice (an Undo of the
 * fixed moments, say). */
export function setNotice(html) {
  say(html);
}
