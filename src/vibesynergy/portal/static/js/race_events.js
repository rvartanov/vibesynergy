// Races and events on Planning & progress (#91): the races with a countdown and the
// projected race-day form, the other events that matter to the plan (group training, camp,
// holiday, not available), and one form to add, change or delete either. The server checks
// it with the same function as the MCP (query/race_events.py), refuses a second copy of
// one that is already there, and copies it to intervals.icu. A change that reshapes the
// season plan (a new race or event, a delete, another date, priority, distance, sport or
// kind) first shows a preview (#245, plan_preview.js): carry it out, keep it as a draft or
// cancel. A change of the name, place, link, notes or times saves at once. Open drafts of
// races and events are listed in the card.
// While the form is open the page does not refresh by itself, and what you type is kept in
// this tab (#266, dirty_forms.js): after a reload the card offers it back, until you save,
// carry it out, keep it as a draft or cancel.
import { get, post } from "./api.js";
import { dropUnsaved, keepUnsaved, markDirty, offerRestore, storedUnsaved } from "./dirty_forms.js";
import { esc, isNum, longDate, number } from "./format.js";
import { N, t } from "./i18n.js";
import { zoneText } from "./form_block.js";
import { bindDrafts, changeProblem, draftsHtml, loadDrafts, outcomeText, previewChange } from "./plan_preview.js";

const KIND_LABELS = {
  race: N("Race"),
  group_training: N("Group training"),
  camp: N("Training camp"),
  holiday: N("Holiday"),
  unavailable: N("Not available"),
  other: N("Other event"),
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
const FIELDS = ["kind", "name", "date", "end_date", "sport", "distance_km", "priority", "start_time", "goal_time", "location", "url", "notes"];

function countdown(days) {
  if (days === 0) return t("Today");
  if (days === 1) return t("{n} day to go", { n: number(days) });
  return t("{n} days to go", { n: number(days) });
}

function daysBetween(from, to) {
  return Math.round((Date.parse(`${to}T00:00:00Z`) - Date.parse(`${from}T00:00:00Z`)) / 86400000);
}

function editButton(item, readOnly) {
  if (readOnly) return "";
  return `<button class="btn small" type="button" data-race-edit="${esc(item.id)}" aria-label="${esc(t("Edit {name}", { name: item.name }))}">${esc(t("Edit"))}</button>`;
}

function raceRow(item, today, projected, readOnly) {
  const letter = item.priority ? ` <span class="chip race plan-priority">${esc(t("{letter} race", { letter: item.priority }))}</span>` : "";
  const facts = [longDate(item.date)];
  if (item.sport) facts.push(t(SPORT_LABELS[item.sport] || item.sport));
  if (isNum(item.distance_m)) facts.push(`${number(item.distance_m / 1000, item.distance_m % 1000 ? 1 : 0)} km`);
  const p = projected[`${item.date}|${item.name}`];
  const form = p && isNum(p.tsb)
    ? `<div class="sub">${esc(t("Projected race-day form: {zone} (fitness {ctl}, form {tsb})", { zone: zoneText(p.form_zone), ctl: number(p.ctl), tsb: `${p.tsb > 0 ? "+" : ""}${number(p.tsb)}` }))}</div>`
    : "";
  return `<li data-race-id="${esc(item.id)}"><div class="race-days">${esc(countdown(daysBetween(today, item.date)))}</div>
    <div class="race-what"><b>${esc(item.name)}</b>${letter}<div class="sub">${esc(facts.join(" · "))}</div>${form}</div>
    ${editButton(item, readOnly)}</li>`;
}

function eventRow(item, readOnly) {
  const when = item.end_date
    ? t("{from} to {to}", { from: longDate(item.date), to: longDate(item.end_date) })
    : longDate(item.date);
  return `<li data-race-id="${esc(item.id)}"><div class="race-what"><b>${esc(item.name)}</b>
    <div class="sub">${esc(`${t(KIND_LABELS[item.kind] || KIND_LABELS.other)} · ${when}`)}</div></div>
    ${editButton(item, readOnly)}</li>`;
}

function options(pairs, current) {
  return pairs.map(([value, label]) => `<option value="${esc(value)}"${value === (current ?? "") ? " selected" : ""}>${esc(label)}</option>`).join("");
}

function formHtml(item, kinds, sports, draftId = null) {
  const v = item || { kind: "race" };
  const km = isNum(v.distance_m) ? String(Math.round(v.distance_m / 10) / 100) : "";
  const field = (name, label, input, { race = false, hint = "" } = {}) => `<div class="field"${race ? " data-race-only" : ""}>
      <label for="race-${name}">${esc(label)}</label>${input}${hint ? `<p class="sub" id="race-${name}-hint">${esc(hint)}</p>` : ""}</div>`;
  const kindOptions = options(kinds.map((k) => [k, t(KIND_LABELS[k] || k)]), v.kind);
  const sportOptions = options([["", t("No sport")], ...sports.map((s) => [s, t(SPORT_LABELS[s] || s)])], v.sport || "");
  const priorityOptions = options([["", t("Not set")], ["A", "A"], ["B", "B"], ["C", "C"]], v.priority || "");
  const heading = draftId ? t("Edit draft: {name}", { name: v.name || "" }) : item?.id ? t("Edit {name}", { name: item.name }) : t("Add a race or event");
  return `<form class="race-form" data-dirty-key="race-event" data-hold-refresh data-race-form="${esc(v.id || "")}"${draftId ? ` data-draft-id="${esc(String(draftId))}"` : ""} novalidate aria-labelledby="race-form-title">
    <h3 id="race-form-title">${esc(heading)}</h3>
    <div class="race-form-grid">
      ${field("kind", t("What"), `<select id="race-kind" name="kind">${kindOptions}</select>`)}
      ${field("name", t("Name"), `<input id="race-name" name="name" required maxlength="200" autocomplete="off" value="${esc(v.name || "")}">`)}
      ${field("date", t("Date"), `<input id="race-date" name="date" type="date" required value="${esc(v.date || "")}">`)}
      ${field("end_date", t("Last day (if more than one day)"), `<input id="race-end_date" name="end_date" type="date" value="${esc(v.end_date || "")}">`)}
      ${field("sport", t("Sport"), `<select id="race-sport" name="sport">${sportOptions}</select>`)}
      ${field("distance_km", t("Distance (km)"), `<input id="race-distance_km" name="distance_km" type="number" inputmode="decimal" min="0.1" max="1000" step="0.01" value="${esc(km)}">`, { race: true })}
      ${field("priority", t("Priority"), `<select id="race-priority" name="priority" aria-describedby="race-priority-hint">${priorityOptions}</select>`, { race: true, hint: t("Your next A race is your main goal.") })}
      ${field("start_time", t("Start time"), `<input id="race-start_time" name="start_time" type="time" value="${esc(v.start_time || "")}">`)}
      ${field("goal_time", t("Goal time"), `<input id="race-goal_time" name="goal_time" inputmode="numeric" placeholder="3:30:00" aria-describedby="race-goal_time-hint" value="${esc(v.goal_time || "")}">`, { race: true, hint: t("Hours, minutes and seconds, for example 3:30:00.") })}
      ${field("location", t("Location"), `<input id="race-location" name="location" maxlength="200" value="${esc(v.location || "")}">`)}
      ${field("url", t("Link"), `<input id="race-url" name="url" type="url" maxlength="500" placeholder="https://" value="${esc(v.url || "")}">`)}
      ${field("notes", t("Notes"), `<textarea id="race-notes" name="notes" rows="2" maxlength="2000">${esc(v.notes || "")}</textarea>`)}
    </div>
    <p class="notice warning" data-race-error role="alert" hidden></p>
    <p class="actions">
      <button class="btn primary" type="submit">${esc(t("Save"))}</button>
      <button class="btn" type="button" data-race-cancel>${esc(t("Cancel"))}</button>
      ${item?.id ? `<button class="btn" type="button" data-race-delete="${esc(item.id)}">${esc(t("Delete"))}</button>` : ""}
    </p>
  </form>`;
}

function cardHtml(data, projected, readOnly, drafts = []) {
  const today = data.today;
  const races = data.items.filter((i) => i.kind === "race");
  const events = data.items.filter((i) => i.kind !== "race");
  const raceList = races.length
    ? `<ul class="plan-races">${races.map((r) => raceRow(r, today, projected, readOnly)).join("")}</ul>`
    : `<p class="empty">${esc(t("No upcoming races."))}</p>`;
  const eventList = events.length
    ? `<h3>${esc(t("Other events"))}</h3><ul class="plan-races plan-events">${events.map((e) => eventRow(e, readOnly)).join("")}</ul>`
    : "";
  const note = races.length && Object.values(projected).some((p) => isNum(p.tsb))
    ? `<p class="sub">${esc(t("Race-day form is a projection from the plan as it stands now."))}</p>`
    : "";
  return `<h2 id="plan-races-title">${esc(t("Races and events"))}</h2>
    ${raceList}${note}${eventList}
    ${readOnly ? "" : draftsHtml(drafts.filter((d) => d.kind === "race"))}
    ${readOnly ? "" : `<p class="actions"><button class="btn" type="button" data-race-add aria-expanded="false">${esc(t("Add race or event"))}</button></p>`}
    <div data-race-form-slot></div>
    <p class="sub" data-race-status role="status" aria-live="polite"></p>`;
}

function showRaceFields(form) {
  const isRace = form.elements.kind.value === "race";
  for (const el of form.querySelectorAll("[data-race-only]")) el.hidden = !isRace;
}

function formValues(form) {
  const out = {};
  for (const name of FIELDS) out[name] = (form.elements[name]?.value ?? "").trim();
  if (out.kind !== "race") {
    out.priority = "";
    out.goal_time = "";
  }
  return out;
}

// The browser's own check first (required, dates), in the page's language.
function localProblem(values) {
  if (!values.name) return t("Give it a name.");
  if (!values.date) return t("Choose a date.");
  if (values.kind === "race" && !values.sport) return t("Choose the sport of the race.");
  if (values.end_date && values.end_date < values.date) return t("The last day is before the first day.");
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
 * page (`readOnly`) shows the list without the form. */
export async function mountRaceEvents(el, { projection = null, stale = () => false, readOnly = false } = {}) {
  const projected = Object.fromEntries((projection?.races || []).map((r) => [`${r.date}|${r.title}`, r]));
  let data;
  let drafts = [];
  let lastFocus = null;

  async function load() {
    const [reply, found] = await Promise.all([get("races"), readOnly ? [] : loadDrafts()]);
    if (stale()) return false;
    data = reply.data;
    drafts = found;
    el.innerHTML = cardHtml(data, projected, readOnly, drafts);
    return true;
  }

  function status(html) {
    const line = el.querySelector("[data-race-status]");
    if (line) line.innerHTML = html;
  }

  function openForm(item, draftId = null) {
    const slot = el.querySelector("[data-race-form-slot]");
    slot.innerHTML = formHtml(item, data.kinds, data.sports, draftId);
    const form = slot.querySelector("form");
    el.querySelector("[data-race-add]")?.setAttribute("aria-expanded", item ? "false" : "true");
    showRaceFields(form);
    form.elements.name.focus();
  }

  function closeForm() {
    dropUnsaved(UNSAVED);
    el.querySelector("[data-race-form-slot]").innerHTML = "";
    el.querySelector("[data-race-add]")?.setAttribute("aria-expanded", "false");
    (lastFocus && el.contains(lastFocus) ? lastFocus : el.querySelector("[data-race-add]"))?.focus();
  }

  async function reloadAndSay(html, focusId = null) {
    dropUnsaved(UNSAVED); // saved, carried out or kept as a draft: the form closes
    if (!(await load())) return;
    status(html);
    const target = focusId ? el.querySelector(`[data-race-edit="${CSS.escape(focusId)}"]`) : null;
    (target || el.querySelector("[data-race-add]"))?.focus();
  }

  el.addEventListener("click", async (event) => {
    const target = event.target.closest("button");
    if (!target || !el.contains(target)) return;
    if (target.matches("[data-race-add]")) {
      lastFocus = target;
      openForm(null);
    } else if (target.dataset.raceEdit) {
      lastFocus = target;
      openForm(data.items.find((i) => i.id === target.dataset.raceEdit));
    } else if (target.matches("[data-race-cancel]")) {
      closeForm();
    } else if (target.dataset.raceDelete) {
      // A delete reshapes the plan: the preview first (#245).
      const form = target.closest("form[data-race-form]");
      const edit = { subject: "race", action: "delete", id: target.dataset.raceDelete };
      await previewAndChoose(form, edit, target);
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
      const id = edit.id;
      const done = await send(id ? `races/${encodeURIComponent(id)}` : "races", edit.values);
      if (stale()) return;
      if (!done.ok) {
        status("");
        fail(serverProblem(done.error));
        return;
      }
      const saved = done.reply.data.race;
      await reloadAndSay(esc(t("Saved: {name}.", { name: saved?.name || "" })), saved?.id);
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
    await reloadAndSay(line, saved?.action === "delete" ? null : saved?.race?.id || edit.id);
  }

  bindDrafts(el, {
    drafts: () => drafts.filter((d) => d.kind === "race"),
    onEdit: (draft, button) => {
      lastFocus = button;
      openForm(draftItem(draft, data.items), draft.id);
    },
    after: async (text) => reloadAndSay(esc(text)),
  });

  el.addEventListener("submit", async (event) => {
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
    const id = form.dataset.raceForm;
    const edit = id ? { subject: "race", action: "change", id, values } : { subject: "race", action: "add", values };
    await previewAndChoose(form, edit, form.querySelector('button[type="submit"]'));
  });

  if (!(await load()) || readOnly) return;
  const kept = storedUnsaved(UNSAVED);
  if (kept?.values) {
    offerRestore(el, UNSAVED, {
      before: el.querySelector("[data-race-form-slot]"),
      onRestore: () => {
        lastFocus = null;
        openForm(draftItem({ edit: { id: kept.id || undefined, values: kept.values } }, data.items), kept.draftId);
        markDirty(UNSAVED);
        keepUnsaved(UNSAVED, kept);
        status(esc(t("Your unsaved changes are back in the form.")));
      },
      onDiscard: () => el.querySelector("[data-race-add]")?.focus(),
    });
  }
}
