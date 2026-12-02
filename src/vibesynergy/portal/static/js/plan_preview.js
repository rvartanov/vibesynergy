// A preview before your own change of the plan builder settings or a race or event
// reshapes the season plan (#245). The server runs the same engine as a dry run with your
// change applied in memory (query/plan_changes.py, nothing is written) and this dialog shows
// what would change: where the build starts from (#251), per week the phase, kind and hours
// before and after, the sessions added, moved, changed or taken out (listed for the first
// weeks), the taper and recovery around the races, and the warnings. Then you choose:
// - Doorvoeren: carried out at once (one plan revision, with undo and comments), and your AI
//   coach fine-tunes it right after;
// - Opslaan als concept: kept as a draft that changes nothing until you carry it out;
// - Annuleren: nothing happens.
// The dialog is modal (a native <dialog>): focus goes to its heading, Escape cancels, and
// focus returns to the button that opened it.
import { get, post } from "./api.js";
import { dayMonth, esc, hoursMinutes, isNum, longDate, number, userDateTime } from "./format.js";
import { N, t } from "./i18n.js";

const KINDS = { load: N("Load week"), recovery: N("Recovery week"), race: N("Race week"), taper: N("Taper week") };
const PHASES = { base: N("Base"), build: N("Build"), peak: N("Peak"), taper: N("Taper"), race: N("Race week"), recovery: N("Recovery") };
let opened = null;

function phaseText(phase) {
  return PHASES[phase] ? t(PHASES[phase]) : phase || "";
}

function stateText(state) {
  if (!state) return t("none");
  const bits = [phaseText(state.phase), state.kind ? t(KINDS[state.kind] || state.kind) : "", isNum(state.hours) ? hoursMinutes(state.hours * 3600) : ""].filter(Boolean);
  return bits.join(" · ") || t("none");
}

function weekName(week) {
  return week.week != null ? t("Week {n}", { n: week.week }) : t("Week of {date}", { date: dayMonth(week.monday) });
}

function sessionItems(list) {
  const out = [];
  for (const s of list.added) out.push(t("Added: {name}, {date}", { name: s.name || "", date: dayMonth(s.date) }));
  for (const s of list.moved) out.push(t("Moved: {name}, {from} to {date}", { name: s.name || "", from: dayMonth(s.from), date: dayMonth(s.date) }));
  for (const s of list.changed) out.push(t("Changed: {name}, {date}", { name: s.name || "", date: dayMonth(s.date) }));
  for (const s of list.removed) out.push(t("Taken out: {name}, {date}", { name: s.name || "", date: dayMonth(s.date) }));
  return out;
}

function countsText(n) {
  const parts = [];
  if (n.added) parts.push(t("{n} added", { n: n.added }));
  if (n.moved) parts.push(t("{n} moved", { n: n.moved }));
  if (n.changed) parts.push(t("{n} changed", { n: n.changed }));
  if (n.removed) parts.push(t("{n} taken out", { n: n.removed }));
  return parts.join(", ");
}

function weeksHtml(data) {
  if (!data.weeks.length) return "";
  const rows = data.weeks.map((w) => {
    const same = JSON.stringify(w.before) === JSON.stringify(w.after);
    const state = same ? esc(stateText(w.after)) : `${esc(stateText(w.before))} → ${esc(stateText(w.after))}`;
    return `<tr><th scope="row">${esc(weekName(w))}<div class="sub">${esc(dayMonth(w.monday))}</div></th>
      <td>${state}</td><td>${esc(countsText(w.sessions) || "–")}</td></tr>`;
  }).join("");
  return `<h3 id="plan-preview-weeks">${esc(t("Per week"))}</h3>
    <div class="table-wrap"><table class="plan-preview-weeks" aria-labelledby="plan-preview-weeks">
      <thead><tr><th scope="col">${esc(t("Week"))}</th><th scope="col">${esc(t("Phase, kind and hours: before → after"))}</th><th scope="col">${esc(t("Sessions"))}</th></tr></thead>
      <tbody>${rows}</tbody></table></div>`;
}

function listsHtml(data) {
  const listed = data.weeks.filter((w) => w.list);
  if (!listed.length) return "";
  const more = data.weeks.filter((w) => !w.list && Object.values(w.sessions).some(Boolean)).length;
  return `<h3>${esc(t("Sessions in the first weeks"))}</h3>
    <ul class="plain plan-preview-lists">${listed.map((w) => `<li><b>${esc(weekName(w))}</b><ul>${sessionItems(w.list).map((x) => `<li>${esc(x)}</li>`).join("")}</ul></li>`).join("")}</ul>
    ${more ? `<p class="sub">${esc(t("And sessions in {n} later weeks.", { n: more }))}</p>` : ""}`;
}

function raceHtml(race) {
  const name = race.priority ? `${race.title} (${race.priority})` : race.title;
  const head = race.date
    ? t("{name}, {date}", { name, date: dayMonth(race.date) })
    : t("{name}, taken out", { name });
  if (!race.changed) return `<li>${esc(head)}: ${esc(t("taper and recovery stay the same."))}</li>`;
  const weeks = race.weeks
    .filter((w) => JSON.stringify(w.before) !== JSON.stringify(w.after))
    .map((w) => `<li>${esc(dayMonth(w.monday))}: ${esc(stateText(w.before))} → ${esc(stateText(w.after))}</li>`)
    .join("");
  const was = race.priority_before && race.priority_before !== race.priority ? ` ${t("(was {letter})", { letter: race.priority_before })}` : "";
  return `<li>${esc(head + was)}${weeks ? `<ul>${weeks}</ul>` : ""}</li>`;
}

function racesHtml(data) {
  if (!data.races.length) return "";
  return `<h3>${esc(t("Taper and recovery around your races"))}</h3><ul class="plain plan-preview-races">${data.races.map(raceHtml).join("")}</ul>`;
}

function warningText(w) {
  if (w.kind === "large_beyond_horizon") return t("Large change beyond the horizon: {weeks} weeks and {sessions} sessions further ahead change.", { weeks: w.weeks ?? 0, sessions: w.sessions ?? 0 });
  if (w.kind === "kb_rule_missing" && !w.text) return t("A rule is missing in the season method: {rule}. Your AI coach proposes it.", { rule: w.rule || "" });
  return w.text || "";
}

function warningsHtml(data) {
  const lines = data.warnings.map(warningText).filter(Boolean);
  if (!lines.length) return "";
  return `<div class="notice warning plan-preview-warnings"><h3>${esc(t("Note"))}</h3><ul>${lines.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>`;
}

// Build on your recent training (#251): where the new season starts from, as one line.
const START_SPORTS = { run: N("run {hours}"), ride: N("bike {hours}"), swim: N("swim {hours}"), strength: N("strength {hours}") };

function hoursText(h) {
  const cents = Math.round(h * 100);
  return number(h, cents % 100 === 0 ? 0 : cents % 10 === 0 ? 1 : 2);
}

function weekRef(item) {
  return item.week ? t("week {n}", { n: item.week }) : t("the week of {date}", { date: dayMonth(item.monday) });
}

/** The starting point of a build (``start_point``) in words, or "" when there is none. */
export function startPointText(sp) {
  if (!sp) return "";
  if (!sp.used) {
    if (sp.reason === "no_history") return t("No recent training found to build on: the plan starts at your chosen hours.");
    return t("The plan starts from your settings alone: the season method has no rule yet for building on recent training.");
  }
  const split = Object.entries(sp.sports || {}).filter(([, h]) => h > 0)
    .map(([sport, h]) => t(START_SPORTS[sport] || "{hours}", { hours: hoursText(h) })).join(" · ");
  let out = split
    ? t("Last {n} weeks on average {hours} h ({split})", { n: sp.weeks, hours: hoursText(sp.average), split })
    : t("Last {n} weeks on average {hours} h", { n: sp.weeks, hours: hoursText(sp.average) });
  const first = sp.first;
  if (first) {
    out += t("; start {week} at {hours} h", { week: weekRef(first), hours: hoursText(first.hours) });
    const rec = sp.next_recovery;
    if (rec && rec.monday === first.monday) out += t(" (a recovery week)");
    else if (rec?.week) out += t(", recovery week {n} follows your rhythm", { n: rec.week });
    else if (rec) out += t(", the recovery week of {date} follows your rhythm", { date: dayMonth(rec.monday) });
  }
  const extra = [];
  if (sp.race_recovery_weeks) extra.push(t("first {n} recovery week(s) after your race", { n: sp.race_recovery_weeks }));
  if (sp.injuries) extra.push(t("with an open injury the first weeks do not build up faster"));
  if (sp.held) extra.push(t("you are tired, so the first week does not build up"));
  if (sp.missed) extra.push(sp.missed_counted ? t("{n} missed week(s) count in the average", { n: sp.missed }) : t("{n} missed week(s) do not count in the average", { n: sp.missed }));
  if (sp.tests_later?.length) extra.push(t("no new test yet where you tested recently"));
  return `${out}${extra.length ? `; ${extra.join("; ")}` : ""}.`;
}

function startPointHtml(data) {
  const text = startPointText(data.start_point);
  if (!text) return "";
  return `<h3>${esc(t("Starting point"))}</h3><p class="plan-preview-start">${esc(text)}</p>`;
}

function summaryText(data) {
  if (!data.plan) return t("You have no season plan yet, so this changes nothing in your plan now.");
  if (data.error) return t("The plan builder cannot build a season with this: {error}", { error: t(data.error) });
  const n = data.counts;
  if (!n.weeks && !n.targets && !n.sessions) return t("This changes nothing in your season plan.");
  const sessions = countsText(data.sessions);
  return t("From {date}: {weeks} weeks change. Sessions: {sessions}.", {
    date: longDate(data.from_day),
    weeks: data.weeks.length,
    sessions: sessions || t("none"),
  });
}

function bodyHtml(data) {
  return `<p>${esc(summaryText(data))}</p>
    ${startPointHtml(data)}
    ${warningsHtml(data)}
    ${weeksHtml(data)}
    ${listsHtml(data)}
    ${racesHtml(data)}
    <p class="sub">${esc(t("Your AI coach can fine-tune this afterwards."))}</p>`;
}

function dialog() {
  let el = document.querySelector("dialog.plan-preview-dialog");
  if (el) return el;
  el = document.createElement("dialog");
  el.className = "plan-preview-dialog";
  el.setAttribute("aria-labelledby", "plan-preview-title");
  el.setAttribute("aria-describedby", "plan-preview-summary");
  document.body.append(el);
  return el;
}

/** The error a change call gave, in words for the page (a race error keeps its code). */
export function changeProblem(error) {
  if (error?.code === "duplicate") {
    return t("{name} on {date} is already in your races and events. Change that one instead.", {
      name: error.values?.name || "",
      date: error.values?.date ? longDate(error.values.date) : "",
    });
  }
  return t(error?.message || "Could not save.");
}

/**
 * Ask the server what the edits (and drafts) would change. Resolves to the preview, with
 * ``reshapes: false`` when the change does not touch the plan (a name or note) and can be
 * saved directly.
 */
export async function fetchPreview({ edits = [], drafts = [] }) {
  const reply = await post("plan/preview", { edits, drafts });
  return reply.data;
}

/**
 * Show the preview and let the athlete choose. ``opener`` gets focus back. ``allowDraft``
 * offers "Opslaan als concept" (one edit; ``draftId`` updates that draft). Resolves to
 * ``{action: "applied" | "draft" | "cancel", reply}``.
 */
export function choose(data, { edits = [], drafts = [], opener = null, allowDraft = true, draftId = null, title = "" } = {}) {
  const el = dialog();
  const draftable = allowDraft && edits.length === 1 && !drafts.length;
  el.innerHTML = `<div class="quick-head"><h2 id="plan-preview-title" tabindex="-1">${esc(t("What changes in your plan"))}</h2></div>
    ${title ? `<p class="sub">${esc(title)}</p>` : ""}
    <div id="plan-preview-summary">${bodyHtml(data)}</div>
    <p class="notice warning" data-preview-error role="alert" hidden></p>
    <p class="sub" data-preview-status role="status" aria-live="polite"></p>
    <p class="actions">
      <button class="btn primary" type="button" data-preview-apply>${esc(t("Carry out"))}</button>
      ${draftable ? `<button class="btn" type="button" data-preview-draft>${esc(t("Save as draft"))}</button>` : ""}
      <button class="btn" type="button" data-preview-cancel>${esc(t("Cancel"))}</button>
    </p>`;
  if (opened) opened.resolve({ action: "cancel" });
  return new Promise((resolve) => {
    let busy = false;
    const finish = (result) => {
      opened = null;
      el.removeEventListener("click", onClick);
      el.removeEventListener("cancel", onCancel);
      if (el.open) el.close();
      if (opener?.isConnected) opener.focus();
      resolve(result);
    };
    opened = { resolve: finish };
    const status = (text) => { el.querySelector("[data-preview-status]").textContent = text; };
    const problem = (text) => {
      const box = el.querySelector("[data-preview-error]");
      box.textContent = text;
      box.hidden = !text;
    };
    const onCancel = (event) => {
      event.preventDefault();
      if (!busy) finish({ action: "cancel" });
    };
    const onClick = async (event) => {
      const button = event.target.closest("button");
      if (!button || busy) return;
      if (button.matches("[data-preview-cancel]")) return finish({ action: "cancel" });
      const apply = button.matches("[data-preview-apply]");
      if (!apply && !button.matches("[data-preview-draft]")) return;
      busy = true;
      problem("");
      status(apply ? t("Carrying out…") : t("Saving the draft…"));
      try {
        const reply = apply
          ? await post("plan/changes", { edits, drafts })
          : await post("plan/drafts", { edit: edits[0], ...(draftId ? { id: draftId } : {}) });
        busy = false;
        finish({ action: apply ? "applied" : "draft", reply: reply.data });
      } catch (error) {
        busy = false;
        status("");
        problem(changeProblem(error));
      }
    };
    el.addEventListener("click", onClick);
    el.addEventListener("cancel", onCancel);
    el.showModal();
    el.querySelector("#plan-preview-title").focus();
  });
}

/** The status line after a choice, for the page's own aria-live line. */
export function outcomeText(result) {
  if (result.action === "applied") {
    const r = result.reply || {};
    if (r.revision) return t("Carried out: your plan was revised (revision {n}). Your AI coach fine-tunes it next.", { n: r.revision });
    return t("Carried out. Your plan did not need to change.");
  }
  if (result.action === "draft") return t("Saved as a draft. It changes nothing until you carry it out.");
  return t("Nothing changed.");
}

/** Preview the edits, then let the athlete choose; resolves like ``choose``. */
export async function previewChange(options) {
  const data = await fetchPreview(options);
  if (data.reshapes === false) return { action: "direct", data };
  return choose(data, options);
}

// The drafts list, shared by the season view, the plan builder and the races card --------

const ACTION_NAMES = { add: N("new"), change: N("change"), delete: N("delete") };

export function draftTitle(draft) {
  if (draft.kind === "settings") return t("Plan builder settings");
  const what = t(ACTION_NAMES[draft.action] || draft.action || "");
  return `${draft.title || t("Race or event")} (${what})`;
}

/** One list of drafts with Doorvoeren, Bewerken and Weggooien each (``edit`` false: no
 * Bewerken, e.g. on the season view, which links to the page instead). */
export function draftsHtml(drafts, { heading = true, editHref = null, all = false } = {}) {
  if (!drafts?.length) return "";
  const items = drafts.map((d) => {
    const label = draftTitle(d);
    const edit = editHref
      ? `<a class="btn small" href="${esc(editHref(d))}" aria-label="${esc(t("Edit draft: {name}", { name: label }))}">${esc(t("Edit"))}</a>`
      : `<button class="btn small" type="button" data-draft-edit="${esc(String(d.id))}" aria-label="${esc(t("Edit draft: {name}", { name: label }))}">${esc(t("Edit"))}</button>`;
    return `<li data-draft="${esc(String(d.id))}"><div><b>${esc(label)}</b><div class="sub">${esc(t("Saved {when}", { when: userDateTime(d.updated_at) }))}${d.stale ? ` · ${esc(t("its race or event is gone"))}` : ""}</div></div>
      <p class="actions">
        ${d.stale ? "" : `<button class="btn small primary" type="button" data-draft-apply="${esc(String(d.id))}" aria-label="${esc(t("Carry out draft: {name}", { name: label }))}">${esc(t("Carry out"))}</button>`}
        ${d.stale ? "" : edit}
        <button class="btn small" type="button" data-draft-discard="${esc(String(d.id))}" aria-label="${esc(t("Discard draft: {name}", { name: label }))}">${esc(t("Discard"))}</button>
      </p></li>`;
  }).join("");
  const together = all && drafts.filter((d) => !d.stale).length > 1
    ? `<p class="actions"><button class="btn" type="button" data-draft-apply-all>${esc(t("Carry out all drafts together"))}</button></p>`
    : "";
  return `${heading ? `<h3>${esc(t("Drafts"))}</h3>` : ""}<p class="sub">${esc(t("A draft changes nothing in your plan until you carry it out."))}</p>
    <ul class="plain plan-drafts">${items}</ul>${together}`;
}

/**
 * Wire the draft buttons inside ``root``: Doorvoeren previews the draft(s) again and then
 * applies; Weggooien removes it. ``onEdit(draft)`` handles Bewerken; ``after(text, focusSel)``
 * redraws and says what happened.
 */
export function bindDrafts(root, { drafts, onEdit = null, after }) {
  root.addEventListener("click", async (event) => {
    const button = event.target.closest("button");
    if (!button || !root.contains(button)) return;
    const byId = (id) => drafts().find((d) => String(d.id) === String(id));
    if (button.dataset.draftApply || button.matches("[data-draft-apply-all]")) {
      const ids = button.dataset.draftApply ? [Number(button.dataset.draftApply)] : drafts().filter((d) => !d.stale).map((d) => d.id);
      try {
        const data = await fetchPreview({ drafts: ids });
        const result = await choose(data, { drafts: ids, opener: button, allowDraft: false });
        await after(outcomeText(result), result.action === "applied" ? null : button);
      } catch (error) {
        await after(changeProblem(error), button);
      }
    } else if (button.dataset.draftDiscard) {
      const draft = byId(button.dataset.draftDiscard);
      try {
        await post(`plan/drafts/${encodeURIComponent(button.dataset.draftDiscard)}/delete`);
        await after(t("Draft discarded: {name}.", { name: draft ? draftTitle(draft) : "" }), null);
      } catch (error) {
        await after(changeProblem(error), button);
      }
    } else if (button.dataset.draftEdit && onEdit) {
      const draft = byId(button.dataset.draftEdit);
      if (draft) onEdit(draft, button);
    }
  });
}

export async function loadDrafts() {
  const reply = await get("plan/drafts");
  return reply.data.drafts || [];
}

