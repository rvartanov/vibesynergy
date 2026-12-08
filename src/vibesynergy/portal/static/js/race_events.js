// Races and events on Plan → Events (#91, #247): the races with a countdown and the
// projected race-day form, the other events that matter to the plan (a training camp, a
// challenge, a group training, a training you give, not available with its reason such as
// a holiday, other), and one form to add, change or delete either. The kind picker says in
// one line what the chosen kind does to the plan. The server checks it with the same
// function as the MCP (query/race_events.py), refuses a second copy of one that is already
// there, and copies it to intervals.icu. A race or an event saves at once with undo and
// never changes the plan (#424, part 2 for races); after a race (also a deleted one), a
// camp, a challenge, a group training or a time not available a quiet line offers to let
// the AI coach fit the weeks around it (the chat opens with the request written out, not
// sent; for a race the taper before it and the recovery after it, from the KB).
// The list is an accordion (#247): each race or event is one closed row with its name and a
// short summary; opening a row shows its details and its form, and only one is open at a
// time. A new one opens with focus in its first field (the name). Opening another row while
// the open form has unsaved input asks first, in the form: close without saving, or keep
// editing. While the form is open the page does not refresh by itself, and what you type is
// kept in this tab (#266, dirty_forms.js): after a reload the card offers it back, until you
// save, carry it out, keep it as a draft or cancel. Open drafts of races and events are
// listed in this card, and with all drafts on Build a plan (season_view.js).
// An event can repeat and carry a workout (#424, event_repeat.js): the form asks name, kind,
// date, time and duration first; Repeat and Workout are closed rows that open when asked
// for. A repeating event is one row; opening it lists its next dates, each with Change (that
// date's own form; Save and Delete there ask "This event only" or "All future events", like
// a phone calendar) and, for an empty workout, Make one and Ask the AI coach. Deleting a
// repeating event from its own row deletes all its dates. Saving sends the repeat only when
// the Repeat row was changed, so an edit never makes an event repeat by itself. A link with
// ?edit=<id> (from the Calendar) opens that event, or that date of a repeating one.
import { get, post } from "./api.js";
import { dropUnsaved, isDirty, keepUnsaved, markDirty, offerRestore, storedUnsaved } from "./dirty_forms.js";
import { toggleChip } from "./chips.js";
import { ADJUST_KINDS, SESSION_SPORT_LABELS, adjustLine, adjustText, askCoachText, askScope, readRepeat, readSession, repeatHtml, repeatText, scopeAskHtml, sessionHtml, sessionText, syncRepeat, syncSession, touchRepeat } from "./event_repeat.js";
import { esc, isNum, longDate, number, shortDay } from "./format.js";
import { N, t } from "./i18n.js";
import { zoneText } from "./form_block.js";
import { bindDrafts, changeProblem, draftsHtml, loadDrafts, outcomeText, previewChange } from "./plan_preview.js";

const KIND_LABELS = {
  race: N("Race"),
  camp: N("Training camp"),
  tocht: N("Challenge"),
  group_training: N("Group training"),
  coaching_session: N("Coaching a session"),
  unavailable: N("Not available"),
  other: N("Other event"),
};
// What each kind does to the plan, in one line under the kind picker (the owner's words of
// 07-12-2026). The numbers behind it are in the KB article event-kinds.
const KIND_HINTS = {
  race: N("Race: your plan builds up to it, with a taper and recovery."),
  camp: N("Training camp: a lot of training in a few days; your weeks around it are adjusted to it."),
  tocht: N("Challenge: no race, but a real effort; your week is adjusted to it."),
  group_training: N("Group training: you train along in a group; it counts as a session of your week."),
  coaching_session: N("Coaching a session: you are the coach; nothing moves, it counts as light load."),
  unavailable: N("Not available: you are not planned on these days."),
  other: N("Other event: a note in your calendar; your plan stays as it is."),
};
const SPORT_LABELS = {
  run: N("Running"),
  trail: N("Trail running"),
  ride: N("Cycling"),
  swim: N("Swimming"),
  triathlon: N("Triathlon"),
  duathlon: N("Duathlon"),
  other: N("Other sport"),
};
const FIELDS = ["kind", "name", "date", "end_date", "sport", "distance_km", "priority", "start_time", "duration_min", "goal_time", "location", "url", "notes"];
// One date of a repeating event: its id is the series' id, "@" and the date it stands for.
const isOccurrence = (id) => /@\d{4}-\d{2}-\d{2}$/.test(id || "");
const NEXT_DATES = 4; // the next dates an open repeating event lists

function countdown(days) {
  if (days === 0) return t("Today");
  if (days === 1) return t("{n} day to go", { n: number(days) });
  return t("{n} days to go", { n: number(days) });
}

function daysBetween(from, to) {
  return Math.round((Date.parse(`${to}T00:00:00Z`) - Date.parse(`${from}T00:00:00Z`)) / 86400000);
}

function distanceText(item) {
  return isNum(item.distance_m) ? `${number(item.distance_m / 1000, item.distance_m % 1000 ? 1 : 0)} km` : "";
}

/** The one-line summary of a closed row: "12 Apr · Running · 10 km" for a race, "Training
 * camp · 3 May – 9 May" for an event. */
export function raceSummary(item) {
  if (item.kind === "race") {
    return [shortDay(item.date), item.sport ? t(SPORT_LABELS[item.sport] || item.sport) : "", distanceText(item)].filter(Boolean).join(" · ");
  }
  if (item.repeat) {
    const next = item.next ? t("next {date}", { date: shortDay(item.next) }) : "";
    return [repeatText(item.repeat), item.start_time, next].filter(Boolean).join(" · ");
  }
  const when = item.end_date && item.end_date !== item.date ? `${shortDay(item.date)} – ${shortDay(item.end_date)}` : shortDay(item.date);
  return [t(KIND_LABELS[item.kind] || KIND_LABELS.other), when, item.start_time].filter(Boolean).join(" · ");
}

// A closed row: the toggle (countdown for a race, name, priority, summary) and its empty
// panel, filled when it opens.
function rowHtml(item, today) {
  const id = esc(item.id);
  const race = item.kind === "race";
  const letter = race && item.priority ? ` <span class="chip race plan-priority">${esc(t("{letter} race", { letter: item.priority }))}</span>` : "";
  const days = race ? `<span class="race-days">${esc(countdown(daysBetween(today, item.date)))}</span>` : "";
  const from = item.runsynergy ? ` <span class="chip from-runsynergy">${esc(t("From RunSynergy"))}</span>` : "";
  return `<li class="race-item" data-race-id="${id}">
    <button class="race-row" type="button" data-race-edit="${id}" aria-expanded="false" aria-controls="race-panel-${id}">
      ${days}<span class="race-what"><b>${esc(item.name)}</b>${letter}${from}<span class="sub">${esc(raceSummary(item))}</span></span></button>
    <div class="race-panel" id="race-panel-${id}" data-race-panel hidden></div></li>`;
}

// What an open row shows above its form (or alone, in a shared view): the full date, the
// projected race-day form, and the goal, place, link and notes.
function detailsHtml(item, projected, readOnly = false) {
  const lines = [];
  if (item.end_date && item.end_date !== item.date) lines.push(t("{from} to {to}", { from: longDate(item.date), to: longDate(item.end_date) }));
  else lines.push([longDate(item.date), item.start_time].filter(Boolean).join(", "));
  const p = projected[`${item.date}|${item.name}`];
  if (item.kind === "race" && p && isNum(p.tsb)) {
    lines.push(t("Projected race-day form: {zone} (fitness {ctl}, form {tsb})", { zone: zoneText(p.form_zone), ctl: number(p.ctl), tsb: `${p.tsb > 0 ? "+" : ""}${number(p.tsb)}` }));
  }
  if (item.repeat) lines[0] = [repeatText(item.repeat), item.start_time].filter(Boolean).join(", ");
  if (isNum(item.duration_min)) lines.push(t("Takes {n} min", { n: item.duration_min }));
  if (item.goal_time) lines.push(`${t("Goal time")}: ${item.goal_time}`);
  if (item.location) lines.push(`${t("Location")}: ${item.location}`);
  if (item.notes) lines.push(item.notes);
  const link = item.url && /^https?:\/\//.test(item.url) ? `<p class="sub"><a href="${esc(item.url)}" target="_blank" rel="noopener">${esc(t("Link"))}</a></p>` : "";
  const dates = item.repeat ? datesHtml(item, readOnly) : "";
  // An event from RunSynergy (#425): where it comes from, and for a group training the quiet
  // line that the weeks around it can absorb it better, with the AI coach's button.
  const rs = item.runsynergy
    ? `<p class="sub" data-event-from>${esc(t("From RunSynergy: a change or cancellation there follows here. What you change here stays yours."))}</p>${!readOnly && item.kind === "group_training" ? `<p class="sub race-adjust">${esc(adjustLine(item))} <button class="btn small" type="button" data-race-adjust="${esc(item.id)}">${esc(t("Let the AI coach adjust it"))}</button></p>` : ""}`
    : "";
  const workout = !item.repeat && item.session ? `<div class="event-workout"><p class="sub">${esc(t("Workout"))}: ${esc(sessionText(item.session))}</p>${readOnly ? "" : workoutActions(item)}</div>` : "";
  return `<div class="race-details">${lines.map((l) => `<p class="sub">${esc(l)}</p>`).join("")}${rs}${link}${workout}${dates}</div>`;
}

// Make one and Ask the AI coach, on an empty workout of an event or of one date (#424).
function workoutActions(item) {
  if (item.session?.state !== "empty") return "";
  const id = esc(item.id);
  return `<p class="actions"><button class="btn small" type="button" data-workout-make="${id}" aria-label="${esc(t("Make the workout for {date}", { date: shortDay(item.date) }))}">${esc(t("Make one"))}</button>
    <button class="btn small" type="button" data-workout-ask="${id}" aria-label="${esc(t("Ask the AI coach for the workout of {date}", { date: shortDay(item.date) }))}">${esc(t("Ask the AI coach"))}</button></p>
    <div data-workout-slot="${id}"></div>`;
}

// The next dates of a repeating event: each with Change, and its workout when it has one.
function datesHtml(item, readOnly) {
  const next = (item.occurrences || []).filter((o) => o.date >= (item.next || o.date)).slice(0, NEXT_DATES);
  if (!next.length) return "";
  const rows = next.map((o) => {
    const one = { ...item, ...o, repeat: null, session: o.session };
    const facts = [o.start_time, o.changed ? t("changed") : "", o.session ? `${t("Workout")}: ${sessionText(o.session)}` : ""].filter(Boolean).join(" · ");
    const change = readOnly ? "" : `<button class="btn small" type="button" data-occurrence-edit="${esc(o.id)}" aria-label="${esc(t("Change {date}", { date: shortDay(o.date) }))}">${esc(t("Change"))}</button>`;
    return `<li><div><b>${esc(shortDay(o.date))}</b>${facts ? `<div class="sub">${esc(facts)}</div>` : ""}</div>
      <div class="event-date-actions">${change}${readOnly ? "" : workoutActions(one)}</div></li>`;
  }).join("");
  return `<h4 class="event-dates-title">${esc(t("Next dates"))}</h4><ul class="plain event-dates">${rows}</ul>`;
}

function options(pairs, current) {
  return pairs.map(([value, label]) => `<option value="${esc(value)}"${value === (current ?? "") ? " selected" : ""}>${esc(label)}</option>`).join("");
}

function formHtml(item, kinds, sports, draftId = null, { sessionSports = [] } = {}) {
  const v = item || { kind: "race" };
  const occurrence = isOccurrence(v.id);
  const km = isNum(v.distance_m) ? String(Math.round(v.distance_m / 10) / 100) : "";
  const field = (name, label, input, { race = false, event = false, hint = "", attr = "" } = {}) => `<div class="field"${race ? " data-race-only" : ""}${event ? " data-event-only" : ""}${attr ? ` ${attr}` : ""}>
      <label for="race-${name}">${esc(label)}</label>${input}${hint ? `<p class="sub" id="race-${name}-hint">${esc(hint)}</p>` : ""}</div>`;
  const kindOptions = options(kinds.map((k) => [k, t(KIND_LABELS[k] || k)]), v.kind);
  const sportOptions = options([["", t("No sport")], ...sports.map((s) => [s, t(SPORT_LABELS[s] || s)])], v.sport || "");
  const priorityOptions = options([["", t("Not set")], ["A", "A"], ["B", "B"], ["C", "C"]], v.priority || "");
  const heading = draftId
    ? t("Edit draft: {name}", { name: v.name || "" })
    : occurrence
      ? t("Edit {name} on {date}", { name: v.name || "", date: shortDay(v.date) })
      : item?.id ? t("Edit {name}", { name: item.name }) : t("Add a race or event");
  const repeating = Boolean(v.repeat?.byday?.length);
  const deleteLabel = repeating ? t("Delete all dates") : t("Delete");
  return `<form class="race-form" data-dirty-key="race-event" data-hold-refresh data-race-form="${esc(v.id || "")}"${draftId ? ` data-draft-id="${esc(String(draftId))}"` : ""}${occurrence ? " data-occurrence" : ""} novalidate aria-labelledby="race-form-title">
    <h3 id="race-form-title"${item?.id && !occurrence ? ' class="visually-hidden"' : ""}>${esc(heading)}</h3>
    <div class="notice" data-race-leave role="group" aria-labelledby="race-leave-text" hidden>
      <p id="race-leave-text">${esc(t("You have unsaved changes here. Close without saving?"))}</p>
      <p class="actions"><button class="btn primary" type="button" data-race-leave-yes>${esc(t("Close without saving"))}</button>
      <button class="btn" type="button" data-race-leave-no>${esc(t("Keep editing"))}</button></p></div>
    <div class="race-form-grid">
      ${field("name", t("Name"), `<input id="race-name" name="name" required maxlength="200" autocomplete="off" value="${esc(v.name || "")}">`, { attr: "data-name-field" })}
      ${field("kind", t("What"), `<select id="race-kind" name="kind" aria-describedby="race-kind-hint">${kindOptions}</select>`, { hint: t(KIND_HINTS[v.kind] || KIND_HINTS.other) })}
      ${field("date", t("Date"), `<input id="race-date" name="date" type="date" required value="${esc(v.date || "")}">`)}
      ${field("start_time", t("Start time"), `<input id="race-start_time" name="start_time" type="time" value="${esc(v.start_time || "")}">`)}
      ${field("duration_min", t("Duration (min)"), `<input id="race-duration_min" name="duration_min" type="number" inputmode="numeric" min="1" max="1440" step="5" value="${esc(isNum(v.duration_min) ? String(v.duration_min) : "")}">`, { event: true })}
      ${field("end_date", t("Last day (if more than one day)"), `<input id="race-end_date" name="end_date" type="date" value="${esc(v.end_date || "")}">`, { attr: `data-end-date${repeating || occurrence ? " hidden" : ""}` })}
      ${field("sport", t("Sport"), `<select id="race-sport" name="sport">${sportOptions}</select>`)}
      ${field("distance_km", t("Distance (km)"), `<input id="race-distance_km" name="distance_km" type="number" inputmode="decimal" min="0.1" max="1000" step="0.01" value="${esc(km)}">`, { race: true })}
      ${field("priority", t("Priority"), `<select id="race-priority" name="priority" aria-describedby="race-priority-hint">${priorityOptions}</select>`, { race: true, hint: t("Your next A race is your main goal.") })}
      ${field("goal_time", t("Goal time"), `<input id="race-goal_time" name="goal_time" inputmode="numeric" placeholder="3:30:00" aria-describedby="race-goal_time-hint" value="${esc(v.goal_time || "")}">`, { race: true, hint: t("Hours, minutes and seconds, for example 3:30:00.") })}
    </div>
    <div class="event-rows" data-event-only>
      ${occurrence ? "" : repeatHtml(v.repeat, v.date)}
      ${sessionHtml(v.session, sessionSports)}
    </div>
    <div class="race-form-grid">
      ${field("location", t("Location"), `<input id="race-location" name="location" maxlength="200" value="${esc(v.location || "")}">`)}
      ${field("url", t("Link"), `<input id="race-url" name="url" type="url" maxlength="500" placeholder="https://" value="${esc(v.url || "")}">`)}
      ${field("notes", t("Notes"), `<textarea id="race-notes" name="notes" rows="2" maxlength="2000">${esc(v.notes || "")}</textarea>`)}
    </div>
    <p class="notice warning" data-race-error role="alert" hidden></p>
    ${occurrence ? scopeAskHtml() : ""}
    <p class="actions">
      <button class="btn primary" type="submit">${esc(t("Save"))}</button>
      <button class="btn" type="button" data-race-cancel>${esc(t("Cancel"))}</button>
      ${item?.id ? `<button class="btn" type="button" data-race-delete="${esc(item.id)}">${esc(deleteLabel)}</button>` : ""}
    </p>
  </form>`;
}

function cardHtml(data, projected, readOnly, drafts = []) {
  const today = data.today;
  const races = data.items.filter((i) => i.kind === "race");
  const events = data.items.filter((i) => i.kind !== "race");
  const raceList = races.length
    ? `<ul class="plan-races">${races.map((r) => rowHtml(r, today)).join("")}</ul>`
    : `<p class="empty">${esc(t("No upcoming races."))}</p>`;
  const eventList = events.length
    ? `<h3>${esc(t("Other events"))}</h3><ul class="plan-races plan-events">${events.map((e) => rowHtml(e, today)).join("")}</ul>`
    : "";
  const note = races.length && Object.values(projected).some((p) => isNum(p.tsb))
    ? `<p class="sub">${esc(t("Race-day form is a projection from the plan as it stands now."))}</p>`
    : "";
  return `<h2 id="plan-races-title">${esc(t("Races and events"))}</h2>
    <p class="sub">${esc(readOnly ? t("Open one to see its details.") : t("Open one to see or change it. A race change shows what it does to your plan first. An event saves at once, with undo; your AI coach can then fit your weeks around it."))}</p>
    ${raceList}${note}${eventList}
    ${readOnly ? "" : draftsHtml(drafts.filter((d) => d.kind === "race"))}
    <div data-race-form-slot></div>
    ${readOnly ? "" : `<p class="actions"><button class="btn" type="button" data-race-add aria-expanded="false">${esc(t("Add race or event"))}</button></p>`}
    <p class="sub" data-race-status role="status" aria-live="polite"></p>`;
}

function showRaceFields(form) {
  const kind = form.elements.kind.value;
  const isRace = kind === "race";
  for (const el of form.querySelectorAll("[data-race-only]")) el.hidden = !isRace;
  for (const el of form.querySelectorAll("[data-event-only]")) el.hidden = isRace;
  // What the chosen kind does to the plan, while it is chosen.
  form.querySelector("#race-kind-hint").textContent = t(KIND_HINTS[kind] || KIND_HINTS.other);
  // Not available (#424): the name is its reason, and you do not train during it.
  const away = kind === "unavailable";
  const name = form.querySelector("[data-name-field]");
  name.querySelector("label").textContent = away ? t("Reason (optional)") : t("Name");
  form.elements.name.placeholder = away ? t("Holiday, work, …") : "";
  form.elements.name.required = !away;
  const session = form.querySelector("[data-session-box]");
  if (session) session.hidden = away;
}

function formValues(form) {
  const out = {};
  for (const name of FIELDS) out[name] = (form.elements[name]?.value ?? "").trim();
  if (out.kind !== "race") {
    out.priority = "";
    out.goal_time = "";
    // The repeat only when you changed the Repeat row (#424): an edit of the kind, the time
    // or a note leaves the repeat as it is stored.
    if (form.querySelector("[data-repeat-box]") && form.dataset.repeatTouched) out.repeat = readRepeat(form);
    out.session = out.kind === "unavailable" ? {} : readSession(form);
    if (out.kind === "unavailable" && !out.name) out.name = t("Not available");
  } else {
    delete out.duration_min;
  }
  return out;
}

// The browser's own check first (required, dates), in the page's language.
function localProblem(values) {
  if (!values.name) return t("Give it a name.");
  if (!values.date) return t("Choose a date.");
  if (values.kind === "race" && !values.sport) return t("Choose the sport of the race.");
  if (values.end_date && values.end_date < values.date) return t("The last day is before the first day.");
  if (values.repeat?.byday && !values.repeat.byday.length) return t("Pick at least one day.");
  if (values.repeat?.until && values.repeat.until < values.date) return t("The repeat ends before the first date.");
  if (values.session?.sport && !(Number(values.session.duration_min) >= 5)) return t("Give the workout its minutes.");
  if (values.goal_time && !/^\d{1,3}:[0-5]\d:[0-5]\d$/.test(values.goal_time)) return t("Hours, minutes and seconds, for example 3:30:00.");
  return "";
}

function serverProblem(error) {
  if (error.code === "duplicate") {
    return t("{name} on {date} is already in your races and events. Change that one instead.", {
      name: error.values?.name || "",
      date: error.values?.date ? longDate(error.values.date) : "",
    });
  }
  if (error.code === "changed_since") return t("This was changed again after that. Undo the later change first.");
  return t(error.message || "Could not save.");
}

// A draft's values in the shape the form shows (a race's own fields, distance in metres).
function draftItem(draft, items) {
  const edit = draft.edit || {};
  const base = edit.id ? items.find((i) => i.id === edit.id) || { id: edit.id } : {};
  const values = { ...(edit.values || {}) };
  if (values.distance_km !== undefined) {
    values.distance_m = values.distance_km === "" ? null : Number(String(values.distance_km).replace(",", ".")) * 1000;
    delete values.distance_km;
  }
  return { ...base, ...values };
}

async function send(path, body) {
  try {
    return { ok: true, reply: await post(path, body) };
  } catch (error) {
    return { ok: false, error };
  }
}

const UNSAVED = "race-event";

/** Mount the card into `el` (a <section>). `projection` is the planning page's; a shared
 * page (`readOnly`) shows the list without the form. `drafts`: list this card's own drafts
 * (off where the page lists all drafts). `changed()` runs after a race or event was saved,
 * carried out, deleted or put back. `edit`: the id of a race or event (or one date of a
 * repeating one) to open at once. Returns `{ editDraft(draft, opener), reload() }`. */
export async function mountRaceEvents(el, { projection = null, stale = () => false, readOnly = false, drafts: showDrafts = true, changed = () => {}, edit = null } = {}) {
  const projected = Object.fromEntries((projection?.races || []).map((r) => [`${r.date}|${r.title}`, r]));
  let data;
  let drafts = [];
  let lastFocus = null;
  let openId = null; // the open row's id, "new" for a new one, or null
  let pending = null; // what to open once the open form may close

  async function load() {
    const [reply, found] = await Promise.all([get("races"), readOnly || !showDrafts ? [] : loadDrafts()]);
    if (stale()) return false;
    data = reply.data;
    drafts = found;
    openId = null;
    pending = null;
    el.innerHTML = cardHtml(data, projected, readOnly, drafts);
    if (data.converted && !readOnly) {
      // The first read after the update turned the fixed moments into events (#424): say
      // so once, with one Undo.
      const names = [...(data.converted.made || []), ...(data.converted.linked || [])].map((e) => e.name).join(", ");
      status(`${esc(t("Your fixed moments are now repeating events: {names}.", { names }))} <button class="btn small" type="button" data-fixed-undo>${esc(t("Undo"))}</button>`);
      data.converted = null;
    }
    return true;
  }

  function status(html) {
    const line = el.querySelector("[data-race-status]");
    if (line) line.innerHTML = html;
  }

  const rowButton = (id) => el.querySelector(`[data-race-edit="${CSS.escape(id)}"]`);
  const openForm = () => el.querySelector("form[data-race-form]");

  // Close the open row (its form goes; it was saved, cancelled or allowed to go).
  function closeOpen() {
    if (openId === "new") el.querySelector("[data-race-form-slot]").innerHTML = "";
    else if (openId) {
      const button = rowButton(openId);
      const panel = button?.parentElement.querySelector("[data-race-panel]");
      if (panel) {
        panel.innerHTML = "";
        panel.hidden = true;
      }
      button?.setAttribute("aria-expanded", "false");
    }
    el.querySelector("[data-race-add]")?.setAttribute("aria-expanded", "false");
    openId = null;
  }

  // Open a row (`id`, or "new") with `item`'s values; `draftId` when it is a draft. Focus
  // goes to the name.
  function openItem(id, item, draftId = null, { touched = false } = {}) {
    closeOpen();
    if (id === "new" || !rowButton(id)) {
      const slot = el.querySelector("[data-race-form-slot]");
      slot.innerHTML = `<div class="race-item race-new">${formHtml(item, data.kinds, data.sports, draftId, formOptions())}</div>`;
      el.querySelector("[data-race-add]")?.setAttribute("aria-expanded", "true");
      openId = "new";
    } else {
      const button = rowButton(id);
      const panel = button.parentElement.querySelector("[data-race-panel]");
      panel.innerHTML = `${detailsHtml(item, projected, readOnly)}${readOnly ? "" : formHtml(item, data.kinds, data.sports, draftId, formOptions())}`;
      panel.hidden = false;
      button.setAttribute("aria-expanded", "true");
      openId = id;
    }
    const form = openForm();
    if (form) {
      // A restored or draft repeat was changed by you: it is sent again.
      if (touched) touchRepeat(form);
      showRaceFields(form);
      form.elements.name.focus();
    }
  }

  const formOptions = () => ({ sessionSports: data.session_sports || [] });

  // One date of a repeating event (#424): its own form replaces the series' form in the
  // series' open row (opened first when it is closed), or stands on its own when the series
  // has no row in the list. Save and Delete there ask which dates. Focus goes to its name.
  async function openOccurrence(id, opener) {
    let item;
    try {
      item = (await get(`races/${encodeURIComponent(id)}`)).data;
    } catch (error) {
      status(esc(serverProblem(error)));
      return;
    }
    if (stale()) return;
    const seriesId = item.series_id || id.replace(/@\d{4}-\d{2}-\d{2}$/, "");
    if (openId !== seriesId) openItem(rowButton(seriesId) ? seriesId : "new", rowButton(seriesId) ? itemById(seriesId) : null);
    const form = openForm();
    if (!form) return;
    dropUnsaved(UNSAVED);
    form.outerHTML = formHtml(item, data.kinds, data.sports, null, formOptions());
    lastFocus = opener;
    const next = openForm();
    showRaceFields(next);
    next.scrollIntoView({ block: "nearest" });
    next.elements.name.focus();
  }

  // Make one (#424): a small form under the date: sport, minutes and one line on what it is.
  function openWorkoutForm(id, opener) {
    const slot = el.querySelector(`[data-workout-slot="${CSS.escape(id)}"]`);
    if (!slot) return;
    const series = itemById(id.replace(/@\d{4}-\d{2}-\d{2}$/, ""));
    const one = series?.occurrences?.find((o) => o.id === id);
    const item = one ? { ...series, ...one } : itemById(id) || { id, name: "" };
    const key = `workout-${id.replace(/[^a-z0-9]/gi, "-")}`;
    const session = item.session || {};
    const sports = (data.session_sports || []).map((s) => `<option value="${esc(s)}"${s === (session.sport || "run") ? " selected" : ""}>${esc(t(SESSION_SPORT_LABELS[s] || s))}</option>`).join("");
    slot.innerHTML = `<form class="race-form event-workout-form" data-workout-form="${esc(id)}" novalidate aria-labelledby="${key}-title">
      <h4 id="${key}-title">${esc(t("Make the workout for {date}", { date: shortDay(item.date) }))}</h4>
      <div class="race-form-grid">
        <div class="field"><label for="${key}-sport">${esc(t("Sport"))}</label><select id="${key}-sport" name="sport">${sports}</select></div>
        <div class="field"><label for="${key}-minutes">${esc(t("Minutes"))}</label><input id="${key}-minutes" name="duration_min" type="number" inputmode="numeric" min="5" max="1440" step="5" value="${esc(String(session.duration_min ?? 60))}"></div>
      </div>
      <div class="field"><label for="${key}-what">${esc(t("What it is"))}</label><input id="${key}-what" name="description" maxlength="200" autocomplete="off" aria-describedby="${key}-hint">
        <p class="sub" id="${key}-hint">${esc(t("One line, such as: easy run with the group."))}</p></div>
      <p class="notice warning" data-workout-error role="alert" hidden></p>
      <p class="actions"><button class="btn primary" type="submit">${esc(t("Save"))}</button>
        <button class="btn" type="button" data-workout-cancel>${esc(t("Cancel"))}</button></p></form>`;
    slot.dataset.opener = opener?.dataset?.workoutMake || "";
    slot.querySelector("select").focus();
  }

  // Ask the AI coach (#424): the chat opens with the request written out, not sent: the
  // workout of a date, or (``textOf``) fitting the weeks around an event.
  async function askCoach(id, opener, textOf = askCoachText) {
    const series = itemById(id.replace(/@\d{4}-\d{2}-\d{2}$/, ""));
    const one = series?.occurrences?.find((o) => o.id === id);
    const item = one ? { ...series, ...one } : itemById(id);
    if (!item) return;
    const { openChat } = await import("./chat.js");
    await openChat(opener);
    const input = document.getElementById("chat-input");
    if (!input || input.closest("[hidden]")) return; // no AI coach yet: the chat says how to set one up
    input.value = textOf(item);
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.focus();
    input.setSelectionRange(input.value.length, input.value.length);
  }

  // Run `next` now, or, while the open form holds unsaved input, after you allow it to close.
  function whenFree(next) {
    const form = openForm();
    if (!form || !isDirty(UNSAVED)) {
      next();
      return;
    }
    pending = next;
    const ask = form.querySelector("[data-race-leave]");
    ask.hidden = false;
    ask.querySelector("[data-race-leave-no]").focus();
  }

  function cancelForm() {
    const back = openId && openId !== "new" ? rowButton(openId) : null;
    dropUnsaved(UNSAVED);
    closeOpen();
    (back || (lastFocus && el.contains(lastFocus) ? lastFocus : el.querySelector("[data-race-add]")))?.focus();
  }

  async function reloadAndSay(html, focusId = null) {
    dropUnsaved(UNSAVED); // saved, carried out or kept as a draft: the form closes
    if (!(await load())) return;
    status(html);
    const target = focusId ? rowButton(focusId) : null;
    (target || el.querySelector("[data-race-add]") || el.querySelector(".race-row"))?.focus();
    await changed();
  }

  const gone = new Map(); // a deleted race, for its AI coach request (#424 part 2)
  const itemById = (id) => data.items.find((i) => i.id === id) || gone.get(id);

  // After saving a camp, a challenge, a group training or a time not available: one quiet
  // line that the weeks around it can absorb it better, with a button to let the AI coach
  // adjust them. Saving changed nothing in the plan.
  function offerAdjust(saved, said) {
    const series = saved?.series_id ? itemById(saved.series_id) : null;
    const own = series ? series.occurrences?.find((o) => o.id === saved.id) : null;
    // A deleted race is no longer in the list: the saved one stands for it (#424 part 2).
    const item = own ? { ...series, ...own, repeat: null } : series || itemById(saved?.id) || (saved?.kind === "race" ? saved : null);
    if (!item || !ADJUST_KINDS.includes(item.kind)) return;
    if (!itemById(item.id)) gone.set(item.id, item);
    const id = esc(item.id);
    status(`${said}<span class="race-adjust" data-race-adjust-line>${esc(adjustLine(item))} <button class="btn small" type="button" data-race-adjust="${id}">${esc(t("Let the AI coach adjust it"))}</button></span>`);
  }

  el.addEventListener("click", async (event) => {
    if (event.target.closest?.("form[data-race-form] [data-chips]")) {
      if (toggleChip(event, (text) => status(esc(text)))) {
        const form = event.target.closest("form[data-race-form]");
        touchRepeat(form);
        syncRepeat(form); // the summary follows the days
        remember({ target: form });
        return;
      }
    }
    const target = event.target.closest("button");
    if (!target || !el.contains(target)) return;
    if (target.dataset.occurrenceEdit) {
      const id = target.dataset.occurrenceEdit;
      whenFree(() => openOccurrence(id, target));
    } else if (target.dataset.workoutMake) {
      openWorkoutForm(target.dataset.workoutMake, target);
    } else if (target.dataset.workoutAsk) {
      await askCoach(target.dataset.workoutAsk, target);
    } else if (target.dataset.raceAdjust) {
      await askCoach(target.dataset.raceAdjust, target, (item) => adjustText(item, t(KIND_LABELS[item.kind] || KIND_LABELS.other)));
    } else if (target.matches("[data-workout-cancel]")) {
      const slot = target.closest("[data-workout-slot]");
      const back = el.querySelector(`[data-workout-make="${CSS.escape(slot.dataset.workoutSlot)}"]`);
      slot.innerHTML = "";
      back?.focus();
    } else if (target.matches("[data-race-add]")) {
      lastFocus = target;
      if (openId === "new") openForm()?.elements.name.focus();
      else whenFree(() => openItem("new", null));
    } else if (target.dataset.raceEdit) {
      const id = target.dataset.raceEdit;
      lastFocus = target;
      if (openId === id) whenFree(() => cancelForm());
      else whenFree(() => openItem(id, itemById(id)));
    } else if (target.matches("[data-race-leave-yes]")) {
      const next = pending;
      pending = null;
      dropUnsaved(UNSAVED);
      closeOpen();
      next?.();
    } else if (target.matches("[data-race-leave-no]")) {
      pending = null;
      const form = openForm();
      form.querySelector("[data-race-leave]").hidden = true;
      form.elements.name.focus();
    } else if (target.matches("[data-race-cancel]")) {
      cancelForm();
    } else if (target.dataset.raceDelete) {
      // A race or event delete saves at once with Undo (#424); a draft of it is the other way.
      // A repeating event deleted from its own row goes with all its dates; from one date,
      // you are asked first: this date only, or this one and all future ones (#424).
      const form = target.closest("form[data-race-form]");
      if (form?.hasAttribute("data-occurrence")) {
        askScope(form, true);
        return;
      }
      await previewAndChoose(form, { subject: "race", action: "delete", id: target.dataset.raceDelete }, target);
    } else if (target.dataset.scopePick !== undefined) {
      // The answer to "this event only or all future events" (#424); empty is Cancel.
      const form = target.closest("form[data-race-form]");
      const box = form.querySelector("[data-scope-ask]");
      const scope = target.dataset.scopePick;
      const deleting = form.dataset.scopeFor === "delete";
      box.hidden = true;
      const button = deleting ? form.querySelector("[data-race-delete]") : form.querySelector('button[type="submit"]');
      if (!scope) {
        button?.focus();
        return;
      }
      const id = form.dataset.raceForm;
      const edit = deleting ? { subject: "race", action: "delete", id, scope } : { subject: "race", action: "change", id, values: formValues(form), scope };
      await previewAndChoose(form, edit, button);
    } else if (target.matches("[data-fixed-undo]")) {
      const done = await send("races/fixed-moments/undo", {});
      if (stale()) return;
      if (!done.ok) {
        status(esc(serverProblem(done.error)));
        return;
      }
      await reloadAndSay(esc(t("Undone: the events made from your fixed moments are gone.")));
    } else if (target.dataset.raceUndo) {
      const done = await send("races/revert", { audit_id: Number(target.dataset.raceUndo) });
      if (stale()) return;
      if (!done.ok) {
        status(esc(serverProblem(done.error)));
        return;
      }
      const back = done.reply.data.race;
      await reloadAndSay(esc(t("{name} is back.", { name: back?.name || "" })), back?.id);
    }
  });

  // Escape in the open form is Cancel (asked first when it holds unsaved input).
  el.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || !event.target.closest?.("form[data-race-form]")) return;
    if (event.target.tagName === "SELECT") return; // Escape closes its list first
    if (document.querySelector("dialog[open]")) return; // the preview handles its own Escape
    event.preventDefault();
    whenFree(() => cancelForm());
  });

  // What you type stays in this tab, for after a reload (#266).
  const remember = (event) => {
    const form = event.target.closest?.("form[data-race-form]");
    if (!form) return;
    keepUnsaved(UNSAVED, { id: form.dataset.raceForm || "", draftId: form.dataset.draftId ? Number(form.dataset.draftId) : null, values: formValues(form) });
    el.querySelector(`[data-unsaved-restore="${UNSAVED}"]`)?.remove();
  };
  el.addEventListener("input", remember);
  el.addEventListener("change", (event) => {
    const form = event.target.closest("form[data-race-form]");
    if (form && event.target.name === "kind") showRaceFields(form);
    if (form && event.target.closest("[data-repeat-box]")) touchRepeat(form);
    if (form && (event.target.closest("[data-repeat-box]") || event.target.name === "date")) syncRepeat(form);
    if (form && event.target.closest("[data-session-box]")) syncSession(form);
    remember(event);
  });

  // The preview of a change that reshapes the plan, then your choice (#245). A change that
  // does not (a name, a note) saves at once as before.
  async function previewAndChoose(form, edit, opener) {
    const box = form?.querySelector("[data-race-error]");
    const fail = (text) => {
      if (box) {
        box.textContent = text;
        box.hidden = false;
      } else status(esc(text));
    };
    status(esc(t("Working out what it changes…")));
    let result;
    try {
      result = await previewChange({ edits: [edit], opener, draftId: form?.dataset.draftId ? Number(form.dataset.draftId) : null });
    } catch (error) {
      if (stale()) return;
      status("");
      fail(changeProblem(error));
      return;
    }
    if (stale()) return;
    if (result.action === "direct") {
      // No change to the plan (a name, a note, or an event that is no race, #424): saved
      // at once, with Undo.
      const id = edit.id;
      const deleting = edit.action === "delete";
      const scoped = edit.scope ? `?scope=${encodeURIComponent(edit.scope)}` : "";
      const body = edit.scope ? { ...edit.values, scope: edit.scope } : edit.values;
      const done = deleting
        ? await send(`races/${encodeURIComponent(id)}/delete${scoped}`, {})
        : await send(id ? `races/${encodeURIComponent(id)}` : "races", body);
      if (stale()) return;
      if (!done.ok) {
        status("");
        fail(serverProblem(done.error));
        return;
      }
      const saved = done.reply.data.race;
      const said = deleting ? t("Deleted: {name}.", { name: saved?.name || "" }) : t("Saved: {name}.", { name: saved?.name || "" });
      const undo = done.reply.data.audit_id ? ` <button class="btn small" type="button" data-race-undo="${esc(String(done.reply.data.audit_id))}">${esc(t("Undo"))}</button>` : "";
      const focusId = deleting ? null : saved?.series_id || saved?.id;
      await reloadAndSay(`${esc(said)}${undo}`, focusId);
      // A race deleted asks the weeks around it too (#424 part 2); a deleted event does not.
      if ((!deleting || saved?.kind === "race") && !stale()) offerAdjust(saved, `${esc(said)}${undo}`);
      return;
    }
    if (result.action === "cancel") {
      status(esc(t("Nothing changed.")));
      return;
    }
    const saved = (result.reply?.saved || [])[0];
    let line = esc(outcomeText(result));
    if (saved?.action === "delete" && saved.audit_id) {
      line = `${esc(t("Deleted: {name}.", { name: saved.race?.name || "" }))} ${line} <button class="btn small" type="button" data-race-undo="${esc(String(saved.audit_id))}">${esc(t("Undo"))}</button>`;
    }
    await reloadAndSay(line, saved?.action === "delete" ? null : saved?.race?.series_id || saved?.race?.id || edit.id);
  }

  // A draft opens in its own row (an edit) or as a new one (an addition).
  function editDraft(draft, opener = null) {
    lastFocus = opener;
    const item = draftItem(draft, data.items);
    const id = draft.edit?.id && rowButton(draft.edit.id) ? draft.edit.id : "new";
    whenFree(() => {
      openItem(id, item, draft.id, { touched: "repeat" in (draft.edit?.values || {}) });
      openForm()?.scrollIntoView({ block: "nearest" });
    });
  }

  if (showDrafts) {
    bindDrafts(el, {
      drafts: () => drafts.filter((d) => d.kind === "race"),
      onEdit: (draft, button) => editDraft(draft, button),
      after: async (text) => reloadAndSay(esc(text)),
    });
  }

  el.addEventListener("submit", async (event) => {
    const made = event.target.closest("form[data-workout-form]");
    if (made) {
      event.preventDefault();
      const box = made.querySelector("[data-workout-error]");
      const minutes = Number(made.elements.duration_min.value);
      const body = { sport: made.elements.sport.value, duration_min: minutes, description: made.elements.description.value.trim() };
      if (!(minutes >= 5)) {
        box.textContent = t("Give the workout its minutes.");
        box.hidden = false;
        return;
      }
      if (!body.description) {
        box.textContent = t("Say in one line what the workout is.");
        box.hidden = false;
        return;
      }
      const done = await send(`races/${encodeURIComponent(made.dataset.workoutForm)}/workout`, body);
      if (stale()) return;
      if (!done.ok) {
        box.textContent = serverProblem(done.error);
        box.hidden = false;
        return;
      }
      await reloadAndSay(esc(t("Workout made: {name}. It goes to your watch with the plan.", { name: body.description })));
      return;
    }
    const form = event.target.closest("form[data-race-form]");
    if (!form) return;
    event.preventDefault();
    const box = form.querySelector("[data-race-error]");
    const values = formValues(form);
    const problem = localProblem(values);
    if (problem) {
      box.textContent = problem;
      box.hidden = false;
      return;
    }
    box.hidden = true;
    if (form.hasAttribute("data-occurrence")) {
      askScope(form, false); // this event only, or all future events (#424)
      return;
    }
    const id = form.dataset.raceForm;
    const edit = id ? { subject: "race", action: "change", id, values } : { subject: "race", action: "add", values };
    await previewAndChoose(form, edit, form.querySelector('button[type="submit"]'));
  });

  const api = {
    editDraft,
    reload: async () => {
      if (openForm()) return; // never over a form that is open
      await load();
    },
  };
  // A link from the Calendar (?edit=<id>): that event's row opens, or for one date of a
  // repeating event that date's own form (only its row in a shared view).
  async function openLinked(id) {
    const seriesId = id.replace(/@\d{4}-\d{2}-\d{2}$/, "");
    if (isOccurrence(id) && !readOnly) await openOccurrence(id, null);
    else if (rowButton(seriesId)) openItem(seriesId, itemById(seriesId));
    else return;
    openForm()?.scrollIntoView({ block: "nearest" });
  }

  if (!(await load())) return api;
  if (readOnly) {
    if (edit) await openLinked(edit);
    return api;
  }
  const kept = storedUnsaved(UNSAVED);
  if (kept?.values) {
    offerRestore(el, UNSAVED, {
      before: el.querySelector("[data-race-form-slot]"),
      onRestore: () => {
        lastFocus = null;
        const item = draftItem({ edit: { id: kept.id || undefined, values: kept.values } }, data.items);
        openItem(kept.id && rowButton(kept.id) ? kept.id : "new", item, kept.draftId, { touched: "repeat" in kept.values });
        markDirty(UNSAVED);
        keepUnsaved(UNSAVED, kept);
        status(esc(t("Your unsaved changes are back in the form.")));
      },
      onDiscard: () => el.querySelector("[data-race-add]")?.focus(),
    });
  } else if (edit) {
    await openLinked(edit);
  }
  return api;
}
