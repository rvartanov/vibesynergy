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
// Storage stays the race table and its API (races/…): phase d unifies it.
import { get, post } from "./api.js";
import { chipValues, chipsHtml, toggleChip } from "./chips.js";
import { ADJUST_KINDS, CODES, SESSION_SPORT_LABELS, adjustLine, adjustText, askCoachText, repeatText, sessionText } from "./event_repeat.js";
import { dropUnsaved, fillForm, keepUnsaved, markDirty, offerRestore, snapshotOf, storedUnsaved } from "./dirty_forms.js";
import { addDays, clockOfMinutes, esc, isNum, number, parseClock, shortDay } from "./format.js";
import { N, language, t } from "./i18n.js";

/** The kinds of a calendar item in the order the picker shows them, and their names. The
 * stored kind of a note stays ``other``. */
export const ITEM_KINDS = ["workout", "coaching_session", "group_training", "camp", "tocht", "unavailable", "other"];
export const KIND_LABELS = {
  race: N("Race"),
  workout: N("Workout"),
  coaching_session: N("Coaching a session"),
  group_training: N("Group training"),
  camp: N("Training camp"),
  tocht: N("Challenge"),
  unavailable: N("Not available"),
  other: N("Note"),
};
/** A kind's name as shown. Kind names have their own keys ("kind: Workout"): "Workout" alone
 * is the workout row below the kind, which reads differently in Dutch. */
export function kindLabel(kind) {
  const name = KIND_LABELS[kind] || KIND_LABELS.other;
  const translated = t(`kind: ${name}`);
  return translated === `kind: ${name}` ? t(name) : translated;
}
// What each kind does to the plan, in one line under the kind (the numbers behind it are in
// the KB article event-kinds).
const KIND_HINTS = {
  race: N("Race: your plan builds up to it, with a taper and recovery."),
  workout: N("Workout: your own training at a set time; its workout decides the load."),
  camp: N("Training camp: a lot of training in a few days; your weeks around it are adjusted to it."),
  tocht: N("Challenge: no race, but a real effort; your week is adjusted to it."),
  group_training: N("Group training: you train along in a group; it counts as a session of your week."),
  coaching_session: N("Coaching a session: you are the coach; nothing moves, it counts as light load."),
  unavailable: N("Not available: you are not planned on these days."),
  other: N("Note: only in your calendar; it does nothing to your load or plan."),
};
const DISTANCES = [5, 10, 21.1, 42.2];
const PRIORITY_HINTS = {
  A: N("A: your whole plan works towards it, with a taper before it."),
  B: N("B: an important race; your plan makes room for it."),
  C: N("C: a race as training; your plan keeps going."),
};
const EVERY = [1, 2, 3, 4];
// A small note icon (Lucide "sticky-note", ISC licence), decorative.
export const NOTE_ICON = `<svg class="ds-i" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="M16 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V8Z"/><path d="M15 3v4a2 2 0 0 0 2 2h4"/></svg>`;

const isOccurrence = (id) => /@\d{4}-\d{2}-\d{2}$/.test(id || "");
const weekdayOf = (iso) => (new Date(`${iso}T00:00:00Z`).getUTCDay() + 6) % 7;
const toMinutes = (hhmm) => {
  const [h, m] = String(hhmm || "").split(":").map(Number);
  return Number.isFinite(h) && Number.isFinite(m) ? h * 60 + m : null;
};
document.addEventListener("focusin", (e) => console.log("DBG focus", e.target.outerHTML.slice(0, 70)));
document.addEventListener("keydown", (e) => console.log("DBG key", e.key, e.target.outerHTML.slice(0, 50)), true);
document.addEventListener("click", (e) => console.log("DBG click", e.target.outerHTML.slice(0, 60), e.isTrusted, e.detail), true);
// Kept unsaved input of the open sheet, for after a reload (#266, interface rule 4).
const UNSAVED = "item-sheet";
const clockOf = (minutes) => `${String(Math.floor(minutes / 60) % 24).padStart(2, "0")}:${String(minutes % 60).padStart(2, "0")}`;

/** One line for a race card: "Sat 31 Dec · 10 km · goal 0:45:00". */
export function raceLine(item) {
  const km = isNum(item.distance_m) ? `${number(item.distance_m / 1000, item.distance_m % 1000 ? 1 : 0)} km` : "";
  return [shortDay(item.date), item.location || "", km, item.goal_time ? t("goal {time}", { time: item.goal_time }) : t("no goal time")].filter(Boolean).join(" · ");
}

// The lists the form needs (kinds, sports, the workout sports), read once.
let lists = null;
function loadLists() {
  lists ||= get("races").then((r) => r.data, () => ({ session_sports: Object.keys(SESSION_SPORT_LABELS) }));
  return lists;
}
let library = null;
function loadLibrary() {
  library ||= get("workout-library", { lang: language() }).then((r) => r.data.templates || [], () => []);
  return library;
}

// What the page says after a save or delete: one line with Undo and, for a kind the plan
// can absorb better, the AI coach's offer. Kept here until the page has drawn itself again.
let notice = null;

function options(pairs, current) {
  return pairs.map(([value, label]) => `<option value="${esc(value)}"${String(value) === String(current ?? "") ? " selected" : ""}>${esc(label)}</option>`).join("");
}

// A date that reads in the region's format; the real date field lies over it.
function dayChip(name, value, label) {
  return `<span class="item-chip item-day"><span aria-hidden="true" data-day-shown="${name}">${esc(value ? shortDay(value) : "")}</span><input type="date" name="${name}" value="${esc(value || "")}" aria-label="${esc(label)}" required></span>`;
}

// A clock time in the region's clock (24-hour by default), typed: a native time field shows
// AM/PM in some browsers whatever the region says. Read back with parseClock.
function timeChip(name, value, label) {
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

// The distance of a race: chips for the usual ones and Other. One small piece on its own:
// the sport will decide the distances (and the legs of a multisport race), so this is the
// part that gets replaced.
function distanceFieldHtml(v) {
  const km = isNum(v.distance_m) ? Math.round(v.distance_m / 10) / 100 : null;
  const preset = DISTANCES.find((d) => km !== null && Math.abs(d - km) < 0.05);
  const other = km !== null && preset === undefined;
  const chips = DISTANCES.map((d) => `<label class="item-pick"><input type="radio" name="distance_pick" value="${d}"${preset === d ? " checked" : ""}><span>${esc(number(d, d % 1 ? 1 : 0))} km</span></label>`).join("");
  return `<fieldset class="item-row item-big" data-distance-field><legend class="item-k">${esc(t("Distance"))}</legend>
      <div class="item-picks">${chips}<label class="item-pick"><input type="radio" name="distance_pick" value="other"${other ? " checked" : ""}><span>${esc(t("Other distance"))}</span></label></div>
      <label class="item-other" data-distance-other${other ? "" : " hidden"}><span>${esc(t("Distance (km)"))}</span> <input class="item-chip" name="distance_km" type="number" inputmode="decimal" min="0.1" max="1000" step="0.01" value="${esc(other ? String(km) : "")}"></label>
    </fieldset>`;
}

function readDistance(form) {
  const pick = form.querySelector('input[name="distance_pick"]:checked')?.value;
  return pick === "other" ? form.elements.distance_km.value : pick || "";
}

// The Sport row's place, directly under the kind (#424: every item gets a sport; its own
// design follows). Until then a race keeps its stored sport, running for a new one.
function sportSlotHtml(v) {
  return `<div data-sport-slot><input type="hidden" name="sport" value="${esc(v.sport || "run")}"></div>`;
}

function raceBlockHtml(v) {
  const priority = ["A", "B", "C"].map((p) => `<label class="item-pick item-priority"><input type="radio" name="priority" value="${p}"${v.priority === p ? " checked" : ""}><span>${p}</span></label>`).join("");
  return `<div class="item-block" data-race-only>
      ${distanceFieldHtml(v)}
      <fieldset class="item-row item-big"><legend class="item-k">${esc(t("Priority"))}</legend>
        <div class="item-picks item-priorities">${priority}</div>
        <p class="item-eff" data-priority-hint>${esc(v.priority ? t(PRIORITY_HINTS[v.priority]) : t("Choose A, B or C."))}</p>
      </fieldset>
      <div class="item-row"><label class="item-k" for="item-goal">${esc(t("Goal time"))}</label><input class="item-chip" id="item-goal" name="goal_time" inputmode="numeric" placeholder="0:45:00" aria-describedby="item-goal-hint" value="${esc(v.goal_time || "")}"></div>
      <p class="item-eff item-pad" id="item-goal-hint">${esc(t("Hours, minutes and seconds, may stay empty."))}</p>
    </div>`;
}

function workoutBlockHtml(v, sports, { fromSource = false } = {}) {
  const session = v.session;
  const sportOptions = options(sports.map((s) => [s, t(SESSION_SPORT_LABELS[s] || s)]), session?.sport || "run");
  const remove = session ? `<button class="btn small danger" type="button" data-workout-remove>${esc(fromSource ? t("Delete workout") : t("Remove workout"))}</button>` : "";
  return `<div class="item-block" data-event-only data-workout-box>
      <div class="item-row"><span class="item-k" id="item-workout-label">${esc(t("Workout"))}</span>
        <span class="item-v" data-workout-shown>${esc(session ? sessionText(session) : t("None"))}</span>
        <span class="item-v item-todo" data-workout-todo hidden>${esc(t("Workout still to add"))}</span>
        <button class="btn small" type="button" data-workout-add aria-describedby="item-workout-label" aria-expanded="false">${esc(session ? t("Change") : t("Add"))}</button></div>
      ${remove ? `<div class="item-row">${remove}</div>` : ""}
      ${fromSource && session ? `<p class="item-eff item-pad">${esc(t("Delete the workout and it is not on your watch. You can have it made again later."))}</p>` : ""}
      <div class="item-choose" data-workout-choose role="group" aria-label="${esc(t("Add a workout to this item"))}" hidden>
        <button class="btn" type="button" data-workout-mode="build">${esc(t("Build it now"))}</button>
        <button class="btn" type="button" data-workout-mode="library">${esc(t("Pick from the library"))}</button>
        <button class="btn" type="button" data-workout-mode="coach">${esc(t("Let the AI coach make it"))}</button>
      </div>
      <div class="item-more" data-workout-more hidden>
        <div class="item-row"><label class="item-k" for="item-wsport">${esc(t("Sport"))}</label><select class="item-select" id="item-wsport" name="session_sport">${sportOptions}</select></div>
        <div class="item-row"><label class="item-k" for="item-wmin">${esc(t("Minutes"))}</label><input class="item-chip" id="item-wmin" name="session_minutes" type="number" inputmode="numeric" min="5" max="1440" step="5" value="${esc(String(session?.duration_min ?? 60))}"></div>
        <div class="item-row" data-mode-only="build"><label class="item-k" for="item-what">${esc(t("What it is"))}</label><input id="item-what" name="workout_what" maxlength="200" autocomplete="off" placeholder="${esc(t("easy run with the group"))}"></div>
        <div class="item-row" data-mode-only="library"><label class="item-k" for="item-template">${esc(t("Ready workout"))}</label><select class="item-select" id="item-template" name="template_id"><option value="">${esc(t("Loading…"))}</option></select></div>
        <p class="item-eff item-pad" data-mode-only="coach">${esc(t("After saving, the chat opens with the request for your AI coach written out."))}</p>
        <label class="item-row item-check" data-repeat-workout hidden><input type="checkbox" name="repeat_workout" checked> ${esc(t("Repeat the workout too"))}</label>
      </div>
    </div>`;
}

function sheetHtml(v, { isNew, race, fromSource, sessionSports }) {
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
    ? `<div class="item-row"><span class="item-k">${esc(t("Kind"))}</span><span class="item-v"><span class="item-dot" data-kind="${esc(kind)}"></span>${esc(kindLabel(kind))}</span></div>${sportSlotHtml(v)}`
    : `<div class="item-block item-kind" data-event-only><div class="item-row item-big"><label class="item-k" for="item-kind">${esc(t("Kind"))}</label>
        <span class="item-v"><span class="item-dot" data-kind-dot data-kind="${esc(v.kind || "other")}"></span><select class="item-select" id="item-kind" name="kind" aria-describedby="item-kind-hint">${options(ITEM_KINDS.map((k) => [k, kindLabel(k)]), v.kind || "other")}</select></span>
        <p class="item-eff" id="item-kind-hint">${esc(t(KIND_HINTS[v.kind || "other"]))}</p></div></div>
      <div class="item-block item-kind" data-race-only><div class="item-row item-big"><span class="item-k">${esc(t("Kind"))}</span>
        <span class="item-v"><span class="item-dot" data-kind="race"></span>${esc(t("Race"))}</span><p class="item-eff">${esc(t(KIND_HINTS.race))}</p></div></div>
      ${sportSlotHtml(v)}`;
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
    <div class="item-block item-bar" data-kind-bar data-kind="${esc(kind)}">
      ${fromSource ? kindRow : ""}
      <div class="item-row"><span class="item-k">${esc(t("Starts"))}</span><span class="item-v">${dayChip("date", v.date, t("Start date"))}${timeChip("start_time", start, t("Start time"))}</span></div>
      <div class="item-row"><span class="item-k">${esc(t("Ends"))}</span><span class="item-v">${dayChip("end_day", endDay, t("End date"))}${timeChip("end_time", end, t("End time"))}</span></div>
      <label class="item-row"><span class="item-k">${esc(t("All day"))}</span><input class="item-switch" type="checkbox" role="switch" name="all_day"${allDay ? " checked" : ""}></label>
      ${fromSource ? (v.repeat || v.series_repeat ? repeatRowHtml(v, true) : "") : repeatRowHtml(v, occurrence)}
    </div>
    ${fromSource ? `<p class="item-eff item-pad">${esc(t("These come from RunSynergy and are changed there. This item cannot be deleted here."))}</p>` : ""}
    ${race || isNew ? raceBlockHtml(v) : ""}
    <div class="item-block"><div class="item-row"><label class="item-k" for="item-location">${esc(t("Location"))}</label><input id="item-location" name="location" maxlength="200" placeholder="${esc(t("Add"))}" value="${esc(v.location || "")}"${lock}></div></div>
    ${fromSource ? "" : kindRow}
    ${race && !isNew ? "" : workoutBlockHtml(v, sessionSports, { fromSource })}
    <div class="item-block">
      <div class="item-row item-big"><label class="item-k" for="item-notes">${esc(t("Notes"))}</label><textarea id="item-notes" name="notes" rows="2" maxlength="2000">${esc(v.notes || "")}</textarea></div>
      <div class="item-row"><label class="item-k" for="item-url">${esc(t("Link"))}</label><input id="item-url" name="url" type="url" maxlength="500" placeholder="https://" value="${esc(v.url || "")}"${lock}></div>
    </div>
    <p class="notice warning" data-item-error role="alert" hidden></p>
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
  const pick = form.querySelector('input[name="distance_pick"]:checked')?.value;
  const other = form.querySelector("[data-distance-other]");
  if (other) other.hidden = pick !== "other";
  const priority = form.querySelector('input[name="priority"]:checked')?.value;
  const priorityHint = form.querySelector("[data-priority-hint]");
  if (priorityHint) priorityHint.textContent = priority ? t(PRIORITY_HINTS[priority]) : t("Choose A, B or C.");
  const box = form.querySelector("[data-workout-box]");
  if (box && !race) box.hidden = kind === "unavailable" || kind === "other";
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
  if (race) {
    v.distance_km = readDistance(form);
    v.sport = form.elements.sport.value;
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
    v.session = { sport: form.elements.session_sport.value, duration_min: minutes };
  }
  if (v.kind === "unavailable" || v.kind === "other") v.session = {};
  return { values: v };
}

/** Open the sheet. `id`: an existing race or item (one date of a repeating one as
 * `<series>@<date>`); else a new one on `date` (`race` true: a race to start with, and the
 * type fixed when `fixedType`). `draft`: a plan draft of a race to open instead (its values;
 * saving it removes the draft). `opener` gets the focus back. `done()` runs after a save or
 * delete, when the page should draw itself again and show the notice (`mountNotice`). */
export async function openItemSheet({ id = null, date = null, race = false, fixedType = false, draft = null, opener = null, done = () => {}, restore = null } = {}) {
  console.log("DBG open", JSON.stringify({id, race, fixedType, h: location.hash, open: !!document.querySelector("dialog.item-sheet[open]")}), new Error().stack.split("\n").slice(1,5).join(" | "));
  // One sheet at a time: an open one closes first, or asks when it holds unsaved input.
  const already = document.querySelector("dialog.item-sheet[open]");
  if (already && !already.leave?.()) return;
  const listsNow = await loadLists();
  let item;
  if (id) {
    try {
      item = (await get(`races/${encodeURIComponent(id)}`)).data;
    } catch {
      notice = { html: esc(t("This item is no longer there.")) };
      await done();
      return;
    }
  } else item = { date: date || new Date().toISOString().slice(0, 10), kind: race ? "race" : "workout", fixedType };
  if (draft) {
    const { distance_km: km, ...rest } = draft.values;
    item = { ...item, ...rest, id: draft.raceId || item.id };
    if (km !== undefined) item.distance_m = km === "" ? null : Number(String(km).replace(",", ".")) * 1000;
  }
  const isNew = !item.id;
  const isRace = (item.kind || "other") === "race";
  if (isNew && !draft) {
    const hour = Math.min(22, new Date().getHours() + 1);
    item.start_time = clockOf(hour * 60);
    item.duration_min = 60;
  }
  const fromSource = Boolean(item.runsynergy);
  // Two quick opens: the first one stays, never two sheets at once.
  if (document.querySelector("dialog.item-sheet[open]")) return;
  // On a wide screen the sheet is a side panel that leaves the calendar usable (board 7); on
  // a phone a full-screen modal sheet.
  const panel = globalThis.matchMedia?.("(min-width: 900px)").matches;
  const dialog = document.createElement("dialog");
  dialog.className = panel ? "item-sheet item-panel" : "item-sheet";
  dialog.setAttribute("aria-labelledby", "item-sheet-title");
  dialog.innerHTML = sheetHtml(item, { isNew, race: isRace, fromSource, sessionSports: listsNow.session_sports || Object.keys(SESSION_SPORT_LABELS) });
  document.body.append(dialog);
  const form = dialog.querySelector("form");
  form.dataset.race = isRace ? "1" : "";
  if (item.session) form.dataset.hasSession = "1";
  let dirty = false;
  if (restore?.snapshot) {
    fillForm(form, restore.snapshot);
    if (restore.repeatTouched) form.dataset.repeatTouched = "1";
    dirty = true;
  }
  sync(form);
  // What you type stays in this tab until you save or close, and comes back after a reload.
  const opened = { id: item.id || null, date: item.date, race: isRace, fixedType: Boolean(fixedType), draft };
  const remember = () => {
    dirty = true;
    markDirty(UNSAVED);
    keepUnsaved(UNSAVED, { opened, snapshot: snapshotOf(form), repeatTouched: Boolean(form.dataset.repeatTouched), workoutMode: form.dataset.workoutMode || "" });
  };
  const close = () => {
    dropUnsaved(UNSAVED);
    dialog.close();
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
  dialog.addEventListener("close", () => {
    console.log("DBG close", item.id || "new", document.activeElement?.outerHTML?.slice(0,60));
    dialog.remove();
    document.body.classList.remove("item-panel-open");
    if (opener?.isConnected) opener.focus();
  });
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
  };
  const changedSome = () => {
    if (fromSource) form.querySelector(".item-ok").disabled = false;
    fail("");
  };

  form.addEventListener("input", () => {
    changedSome();
    remember();
  });
  form.addEventListener("change", (event) => {
    if (event.target.closest("[data-repeat-more]") || event.target.name === "repeat_every") form.dataset.repeatTouched = "1";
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
      const found = await loadLibrary();
      select.innerHTML = options([["", found.length ? t("Choose…") : t("No ready workouts")], ...found.map((w) => [w.id, w.name])], "");
      select.focus();
    } else form.elements.session_sport.focus();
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
    const undo = auditId ? ` <button class="btn small" type="button" data-item-undo="${esc(String(auditId))}">${esc(t("Undo"))}</button>` : "";
    let html = `${esc(said)}${undo}`;
    if (saved && ADJUST_KINDS.includes(saved.kind)) {
      adjustItems.set(saved.id, saved);
      html += ` <span class="race-adjust">${esc(adjustLine(saved))} <button class="btn small" type="button" data-item-adjust="${esc(saved.id)}">${esc(t("Let the AI coach adjust it"))}</button></span>`;
    }
    notice = { html };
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

  dialog.addEventListener("click", async (event) => {
    if (event.target === dialog) return; // the backdrop: nothing, ✕ closes
    if (event.target.closest("[data-chips]") && toggleChip(event, (text) => fail(text))) {
      form.dataset.repeatTouched = "1";
      changedSome();
      return;
    }
    const button = event.target.closest("button");
    if (!button) return;
    if (button.matches("[data-item-close]")) dialog.leave();
    else if (button.matches("[data-item-leave-yes]")) close();
    else if (button.matches("[data-item-leave-no]")) {
      leaveBox.hidden = true;
      (form.elements.name || dialog.querySelector("[data-item-close]")).focus();
    }
    else if (button.matches("[data-item-delete]")) await remove();
    else if (button.matches("[data-workout-add]")) {
      const box = form.querySelector("[data-workout-choose]");
      box.hidden = !box.hidden;
      form.dataset.chooseClosed = box.hidden ? "1" : "";
      button.setAttribute("aria-expanded", String(!box.hidden));
      if (!box.hidden) box.querySelector("button").focus();
    } else if (button.dataset.workoutMode) await chooseMode(button.dataset.workoutMode);
    else if (button.matches("[data-workout-remove]")) {
      form.dataset.workoutRemoved = "1";
      delete form.dataset.workoutMode;
      form.querySelector("[data-workout-shown]").textContent = t("None");
      button.closest(".item-row").remove();
      form.querySelector("[data-workout-more]").hidden = true;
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
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    await save();
  });
  if (restore?.workoutMode) {
    await chooseMode(restore.workoutMode);
    fillForm(form, restore.snapshot);
    sync(form);
  }
}

/** After a reload: offer the sheet's unsaved input back at the top of `host` (Restore opens
 * the sheet again with it, Discard drops it), the way every portal form does (#266).
 * `done` as for openItemSheet. */
export function offerKeptItem(host, { done = () => {}, before = host?.firstChild } = {}) {
  const kept = storedUnsaved(UNSAVED);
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
    el.innerHTML = notice.html;
    notice = null;
  }
  if (el.dataset.bound) return;
  el.dataset.bound = "1";
  el.addEventListener("click", async (event) => {
    const button = event.target.closest("button");
    if (!button) return;
    if (button.dataset.itemUndo) {
      try {
        const reply = await post("races/revert", { audit_id: Number(button.dataset.itemUndo) });
        notice = { html: esc(t("{name} is back.", { name: reply.data.race?.name || "" })) };
      } catch (error) {
        notice = { html: esc(serverProblem(error)) };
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
  notice = { html };
}
