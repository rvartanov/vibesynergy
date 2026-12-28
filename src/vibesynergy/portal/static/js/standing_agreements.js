// Standing agreements about exercises: "this exercise instead of that one", always or every
// other week, and variation in strength, core or mobility. They hold for this plan, every
// rebuild and every new plan until you change or stop them; the AI coach's chat changes the
// same list. One closed row on Plan → Build a plan. Every change first shows which planned
// sessions it alters and what to weigh; only then can it be saved, with one Undo.
import { summarySpan } from "./accordion.js";
import { get, post } from "./api.js";
import { markClean } from "./dirty_forms.js";
import { addDays, esc, longDate, userDate } from "./format.js";
import { language, N, t } from "./i18n.js";

const KINDS = [["strength", N("Strength")], ["core", N("Core")], ["mobility", N("Mobility")]];
const KEY = "standing-agreement";
const SHOWN = 6; // sessions listed before "and more"

const said = (name) => name?.[language()] || name?.en || "";
const kindName = (kind) => t(KINDS.find(([k]) => k === kind)?.[1] || kind);

export function swapTitle(swap) {
  return t("{now} instead of {was}", { now: said(swap.with_name), was: said(swap.replace_name) });
}

/** "Every other week · Strength B · from 7 January", with the athlete's own sets and reps. */
export function swapLine(swap, workouts) {
  const names = (swap.workouts || []).map((id) => said(workouts.find((w) => w.id === id)?.name) || id);
  const dose = [
    swap.sets ? t("{n} sets", { n: swap.sets }) : "",
    swap.reps ? t("{n} reps", { n: swap.reps }) : swap.time || "",
  ].filter(Boolean).join(" × ");
  return [
    swap.weeks === "other" ? t("Every other week") : t("Every week"),
    names.length ? names.join(", ") : t("In every training"),
    t("from {date}", { date: longDate(swap.from) }),
    dose,
  ].filter(Boolean).join(" · ");
}

export function summaryText(data) {
  const vary = KINDS.filter(([k]) => data.vary[k]).map(([, name]) => t(name).toLowerCase());
  return [
    data.swaps.length ? (data.swaps.length === 1 ? t("1 fixed exercise") : t("{n} fixed exercises", { n: data.swaps.length })) : "",
    vary.length ? t("Variation in {what}", { what: vary.join(", ") }) : "",
  ].filter(Boolean).join(" · ") || t("None yet");
}

const option = (value, text, chosen) => `<option value="${esc(value)}"${value === chosen ? " selected" : ""}>${esc(text)}</option>`;

const byName = (a, b) => said(a.name).localeCompare(said(b.name), language());

/** The exercises a workout has (every workout's without one). */
export function exercisesOf(data, workout) {
  const codes = new Set(data.workouts.filter((w) => !workout || w.id === workout).flatMap((w) => w.exercises));
  return data.exercises.filter((e) => codes.has(e.code)).sort(byName);
}

/** What can take an exercise's place: first its equals, then the rest of its kind. */
export function replacements(data, code) {
  const equal = new Set(data.groups.filter((g) => g.codes.includes(code)).flatMap((g) => g.codes));
  equal.delete(code);
  const kinds = new Set(data.workouts.filter((w) => w.exercises.includes(code)).map((w) => w.kind));
  const others = data.exercises.filter((e) => e.code !== code && !equal.has(e.code) && (kinds.has(e.kind) || !e.kind));
  return { equal: data.exercises.filter((e) => equal.has(e.code)).sort(byName), others: others.sort(byName) };
}

function workoutOptions(data, swap) {
  const many = (swap?.workouts || []).length > 1; // chosen in the chat: kept as it is
  const chosen = many ? "keep" : swap?.workouts?.[0] || "";
  return `${option("", t("Every training that has the exercise"), chosen)}
    ${many ? option("keep", swap.workouts.map((id) => said(data.workouts.find((w) => w.id === id)?.name) || id).join(", "), chosen) : ""}
    ${KINDS.map(([kind, name]) => `<optgroup label="${esc(t(name))}">${data.workouts.filter((w) => w.kind === kind).sort(byName).map((w) => option(w.id, said(w.name), chosen)).join("")}</optgroup>`).join("")}`;
}

const wasOptions = (data, workout, chosen) => exercisesOf(data, workout).map((e) => option(e.code, said(e.name), chosen)).join("");

function nowOptions(data, code, chosen) {
  const { equal, others } = replacements(data, code);
  const group = (label, items) => (items.length ? `<optgroup label="${esc(label)}">${items.map((e) => option(e.code, said(e.name), chosen)).join("")}</optgroup>` : "");
  return `${group(t("Trains the same"), equal)}${group(t("Other exercises"), others)}`;
}

function formHtml(data, swap, today) {
  const workout = swap?.workouts?.length === 1 ? swap.workouts[0] : "";
  const was = swap?.replace || exercisesOf(data, workout)[0]?.code || "";
  const own = Boolean(swap?.sets || swap?.reps);
  return `<form class="sa-form" data-sa-form data-hold-refresh data-dirty-key="${KEY}" novalidate>
    <h3 data-sa-form-title tabindex="-1">${esc(swap ? t("Change the agreement") : t("A new agreement"))}</h3>
    <div class="settings-field"><label for="sa-workout">${esc(t("In which training"))}</label>
      <select class="btn" id="sa-workout" name="workout">${workoutOptions(data, swap)}</select></div>
    <div class="settings-field"><label for="sa-was">${esc(t("Instead of"))}</label>
      <select class="btn" id="sa-was" name="was">${wasOptions(data, workout, was)}</select></div>
    <div class="settings-field"><label for="sa-now">${esc(t("I do"))}</label>
      <select class="btn" id="sa-now" name="now">${nowOptions(data, was, swap?.with)}</select></div>
    <fieldset class="settings-field"><legend>${esc(t("How often"))}</legend><div class="item-picks">
      ${[["all", N("Every week")], ["other", N("Every other week")]].map(([value, name]) => `<label class="item-pick"><input type="radio" name="weeks" value="${value}"${(swap?.weeks || "all") === value ? " checked" : ""}><span>${esc(t(name))}</span></label>`).join("")}</div></fieldset>
    <div class="settings-field"><label for="sa-from">${esc(t("From"))}</label>
      <input class="btn" id="sa-from" name="from" type="date" required value="${esc(swap?.from || addDays(today, 1))}"></div>
    <details class="collapsible" name="sa-dose"${own ? " open" : ""}><summary>${esc(t("Your own sets and reps"))} ${summarySpan(t("optional"))}</summary>
      <div class="sa-dose"><div class="settings-field"><label for="sa-sets">${esc(t("Sets"))}</label>
        <input class="btn" id="sa-sets" name="sets" type="number" inputmode="numeric" min="1" max="10" step="1" value="${esc(swap?.sets ?? "")}"></div>
      <div class="settings-field"><label for="sa-reps">${esc(t("Reps"))}</label>
        <input class="btn" id="sa-reps" name="reps" type="number" inputmode="numeric" min="1" max="100" step="1" value="${esc(swap?.reps ?? "")}"></div>
      <label class="check"><input type="checkbox" name="side"${swap?.side === "both" || (!swap?.side && data.sided.includes(swap?.with)) ? " checked" : ""}> ${esc(t("Reps per side"))}</label></div></details>
    <p class="notice error" data-sa-error role="alert" hidden></p>
    <p class="actions"><button class="btn primary" type="submit">${esc(t("See what changes"))}</button>
      <button class="btn" type="button" data-sa-cancel>${esc(t("Cancel"))}</button></p>
  </form>`;
}

function listHtml(data) {
  if (!data.swaps.length) return `<p class="empty">${esc(t("No fixed exercises yet."))}</p>`;
  return `<ul class="plain sa-list" aria-label="${esc(t("Fixed exercises"))}">${data.swaps.map((s) => `<li class="sa-item" data-sa-id="${esc(s.id)}">
    <span><b>${esc(swapTitle(s))}</b><br><span class="sub">${esc(swapLine(s, data.workouts))}</span></span>
    <span class="actions"><button class="btn small" type="button" data-sa-edit="${esc(s.id)}" aria-label="${esc(t("Change: {name}", { name: swapTitle(s) }))}">${esc(t("Change"))}</button>
    <button class="btn small" type="button" data-sa-stop="${esc(s.id)}" aria-label="${esc(t("Stop: {name}", { name: swapTitle(s) }))}">${esc(t("Stop"))}</button></span></li>`).join("")}</ul>`;
}

function varyHtml(data) {
  return `<form data-sa-vary data-dirty-key="${KEY}-vary"><fieldset class="settings-field"><legend>${esc(t("Variation in"))}</legend>
    ${KINDS.map(([kind, name]) => {
      const groups = data.groups.filter((g) => g.kind === kind);
      const weeks = [...new Set(groups.map((g) => g.weeks))].sort((a, b) => a - b);
      const often = weeks.length > 1 ? t("another one every {low} to {high} weeks", { low: weeks[0], high: weeks.at(-1) }) : weeks.length ? t("another one every {n} weeks", { n: weeks[0] }) : "";
      return `<label class="check"><input type="checkbox" name="vary" value="${kind}"${data.vary[kind] ? " checked" : ""}${groups.length ? "" : " disabled"}> <span>${esc(t(name))} <span class="sub">${esc(often || t("The knowledge base has no exercises for this."))}</span></span></label>`;
    }).join("")}</fieldset>
    <p class="sub">${esc(t("Exercises that train the same take turns. Heavy leg exercises change least often, start lighter, and nothing new begins shortly before a race."))}</p>
    <p class="actions"><button class="btn" type="submit">${esc(t("See what changes"))}</button></p></form>`;
}

export function considerationText(item) {
  if (item.kind === "differs") return said(item.text);
  if (item.kind === "no_equal") return t("These two do not train the same. What the first one built up gets less attention.");
  if (item.kind === "race") return t("This starts shortly before your race on {date}. A new heavy leg exercise can make you sore in the first weeks; after the race is a better moment.", { date: longDate(item.date) });
  if (item.kind === "kept_out") return t("One of your limits or your equipment does not allow the new exercise now, so it stays out until that changes.");
  return "";
}

function previewHtml(found) {
  const sessions = found.sessions;
  const line = (s) => `<li><b>${esc(userDate(s.date))}</b> ${esc(s.name)}<br><span class="sub">${s.swaps.map((x) => esc(t("{was} becomes {now}", x))).join("<br>")}</span></li>`;
  const rest = sessions.slice(SHOWN);
  return `<div class="sa-preview" role="group" aria-labelledby="sa-preview-title"><h3 id="sa-preview-title" tabindex="-1">${esc(sessions.length ? (sessions.length === 1 ? t("This changes 1 training") : t("This changes {n} trainings", { n: sessions.length })) : t("No planned training changes now"))}</h3>
    ${sessions.length ? `<ul class="plain sa-sessions">${sessions.slice(0, SHOWN).map(line).join("")}</ul>` : `<p>${esc(t("It counts for later trainings that have the exercise."))}</p>`}
    ${rest.length ? `<details class="collapsible" name="sa-rest"><summary>${esc(t("And {n} more", { n: rest.length }))}</summary><ul class="plain sa-sessions">${rest.map(line).join("")}</ul></details>` : ""}
    ${found.considerations.map((c) => `<p class="notice ${c.kind === "differs" ? "info" : "warning"}">${esc(considerationText(c))}</p>`).join("")}
    <p class="sub">${esc(t("Only the exercises change; the days, hours and recovery weeks stay."))}</p>
    <p class="actions"><button class="btn primary" type="button" data-sa-save>${esc(t("Save"))}</button>
      <button class="btn" type="button" data-sa-back>${esc(t("Cancel"))}</button></p></div>`;
}

/** The closed row; `host` is replaced by it. */
export async function mountAgreements(host, { stale = () => false, today, open = false, changed = () => {} } = {}) {
  let data;
  try {
    data = (await get("plan/agreements")).data;
  } catch (error) {
    if (!stale() && host.isConnected) host.innerHTML = `<p class="notice error" role="alert">${esc(t("This part could not load"))}: ${esc(error.message)}</p>`;
    return;
  }
  if (stale() || !host.isConnected) return;
  host.innerHTML = `<details class="collapsible card" name="builder-more" data-agreements${open ? " open" : ""}><summary><h2>${esc(t("Standing agreements"))}</h2> ${summarySpan(summaryText(data), "data-sa-summary")}</summary>
    <p class="sub">${esc(t("They hold for this plan, every rebuild and every new plan, until you change or stop them. Your limits and equipment always come first. The AI coach can change this list for you in the chat."))}</p>
    <div data-sa-body></div><p data-sa-status role="status" aria-live="polite"></p></details>`;
  const card = host.querySelector("[data-agreements]");
  const body = card.querySelector("[data-sa-body]");
  const status = card.querySelector("[data-sa-status]");
  let pending = null; // the change the preview shows
  let shown = null; // the form or list behind the preview

  const draw = () => {
    markClean(KEY);
    markClean(`${KEY}-vary`);
    pending = null;
    shown = null;
    card.querySelector("[data-sa-summary]").textContent = summaryText(data);
    body.innerHTML = `${listHtml(data)}<p class="actions"><button class="btn" type="button" data-sa-new>${esc(t("+ Another exercise"))}</button></p>${varyHtml(data)}`;
  };
  draw();

  const fail = (error) => {
    const box = body.querySelector("[data-sa-error]");
    if (box && !box.closest("[hidden]")) {
      box.hidden = false;
      box.textContent = error.message;
    } else status.textContent = error.message;
  };

  async function show(change, button) {
    if (button) button.disabled = true;
    status.textContent = t("Loading…");
    try {
      const { data: found } = await post("plan/agreements/preview", { change });
      if (!card.isConnected) return;
      status.textContent = "";
      pending = change;
      const box = document.createElement("div");
      box.innerHTML = previewHtml(found);
      shown = [...body.children];
      shown.forEach((el) => { el.hidden = true; });
      body.append(box);
      box.querySelector("h3").focus();
    } catch (error) {
      status.textContent = "";
      fail(error);
    }
    if (button) button.disabled = false;
  }

  function undoButton(revision) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "btn small";
    button.textContent = t("Undo");
    button.addEventListener("click", async () => {
      button.disabled = true;
      try {
        await post(`plan/revisions/${revision}/revert`, {});
        data = (await get("plan/agreements")).data;
        draw();
        status.textContent = t("Undone.");
        body.querySelector("[data-sa-new]").focus();
        changed();
      } catch (error) {
        button.disabled = false;
        status.firstChild.textContent = `${t("Not undone: {error}", { error: error.message })} `;
      }
    });
    return button;
  }

  async function save(button) {
    button.disabled = true;
    status.textContent = t("Saving…");
    try {
      const { data: done } = await post("plan/agreements", { change: pending });
      if (!card.isConnected) return;
      data = { ...data, swaps: done.swaps, vary: done.vary };
      draw();
      const text = done.error
        ? t("Saved, but the plan could not follow yet: {error}", { error: done.error })
        : done.waits
          ? t("Saved. Your plan follows as soon as the change that runs now is done.")
          : done.changed === 1 ? t("Saved. 1 training changed.") : t("Saved. {n} trainings changed.", { n: done.changed });
      status.textContent = `${text} `;
      if (done.revision) status.append(undoButton(done.revision));
      body.querySelector("[data-sa-new]").focus();
      changed();
    } catch (error) {
      button.disabled = false;
      status.textContent = t("Not saved: {error}", { error: error.message });
    }
  }

  function openForm(swap) {
    status.textContent = "";
    body.innerHTML = formHtml(data, swap, today);
    const form = body.querySelector("form");
    form.dataset.id = swap?.id || "";
    const f = form.elements;
    const drawNow = () => { f.now.innerHTML = nowOptions(data, f.was.value, f.now.value); drawSide(); };
    const drawSide = () => { f.side.checked = data.sided.includes(f.now.value); };
    f.workout.addEventListener("change", () => {
      f.was.innerHTML = wasOptions(data, f.workout.value === "keep" ? "" : f.workout.value, f.was.value);
      drawNow();
    });
    f.was.addEventListener("change", drawNow);
    f.now.addEventListener("change", drawSide);
    body.querySelector("[data-sa-form-title]").focus();
  }

  function formChange(form) {
    const f = form.elements;
    const before = data.swaps.find((s) => s.id === form.dataset.id);
    const same = before?.with === f.now.value;
    if (!f.from.value) throw new Error(t("Give the day it starts."));
    const whole = (input, high) => {
      if (input.value === "") return input.validity.badInput ? NaN : null;
      const n = Number(input.value);
      return Number.isInteger(n) && n >= 1 && n <= high ? n : NaN;
    };
    const sets = whole(f.sets, 10);
    const reps = whole(f.reps, 100);
    if (Number.isNaN(sets) || Number.isNaN(reps)) throw new Error(t("Sets are 1 to 10 and reps 1 to 100, as whole numbers."));
    return {
      set: {
        ...(before ? { id: before.id } : {}),
        replace: f.was.value,
        with: f.now.value,
        weeks: f.weeks.value,
        from: f.from.value,
        ...(f.workout.value === "keep" ? { workouts: before.workouts } : { workouts: f.workout.value ? [f.workout.value] : [] }),
        sets,
        reps: null, time: null, side: null, // an empty field takes away what stood there
        ...(reps ? { reps, ...(f.side.checked ? { side: "both" } : {}) } : same && before.time ? { time: before.time, ...(before.side ? { side: before.side } : {}) } : {}),
        ...(same && before.rest_s ? { rest_s: before.rest_s } : {}),
      },
    };
  }

  body.addEventListener("click", (event) => {
    const button = event.target.closest("button");
    if (!button) return;
    if (button.matches("[data-sa-new]")) openForm(null);
    else if (button.dataset.saEdit) openForm(data.swaps.find((s) => s.id === button.dataset.saEdit));
    else if (button.dataset.saStop) show({ stop: button.dataset.saStop }, button);
    else if (button.matches("[data-sa-save]")) save(button);
    else if (button.matches("[data-sa-cancel]")) {
      draw();
      body.querySelector("[data-sa-new]").focus();
    } else if (button.matches("[data-sa-back]")) {
      pending = null;
      body.lastElementChild.remove();
      shown.forEach((el) => { el.hidden = false; });
      status.textContent = "";
      (body.querySelector("[data-sa-form-title]") || body.querySelector("[data-sa-new]")).focus();
    }
  });
  body.addEventListener("submit", (event) => {
    event.preventDefault();
    const form = event.target;
    const button = form.querySelector("[type=submit]");
    if (form.matches("[data-sa-vary]")) {
      const vary = {};
      for (const box of form.querySelectorAll('[name="vary"]')) if (box.checked !== Boolean(data.vary[box.value])) vary[box.value] = box.checked;
      if (Object.keys(vary).length) show({ vary }, button);
      else status.textContent = t("Nothing is different yet.");
      return;
    }
    form.querySelector("[data-sa-error]").hidden = true;
    try {
      show(formChange(form), button);
    } catch (error) {
      fail(error);
    }
  });
  if (open) card.scrollIntoView({ block: "start" });
}
