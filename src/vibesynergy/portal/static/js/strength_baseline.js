// A working weight per strength exercise (#448): the athlete enters a weight he knows (or
// bodyweight) with the reps and how hard it felt, and sees what each exercise now starts
// from and why. Used by Training → Performance. Typed fields save only with the Save button;
// the form itself is drawn once, so a field being typed in is never re-rendered: after a save
// only the suggestion and the list below change.
import { get, post } from "./api.js";
import { esc, isoDay, number, userDate } from "./format.js";
import { t } from "./i18n.js";
import { loadText, sourceText } from "./strength_source.js";

const field = (id, label, control, hint = "") =>
  `<div class="settings-field"><label for="${id}">${esc(label)}</label>${control}${hint ? `<p class="sub" id="${id}-hint">${esc(hint)}</p>` : ""}</div>`;

// The felt effort as it was stored (reps in reserve), in the athlete's words.
function feltText(rir) {
  return t("{n} in reserve", { n: number(rir, Number.isInteger(rir) ? 0 : 1) });
}

function entryText(entry) {
  const parts = [`${loadText(entry.weight_kg)} × ${entry.reps}`, feltText(entry.rir), userDate(entry.lifted_on)];
  if (entry.basis === "test") parts.push(t("initial test"));
  return parts.join(" · ");
}

/** The suggestion for one exercise: what it starts from now and where that comes from. */
export function suggestionHtml(item, basic) {
  const s = item?.suggestion;
  if (!s) return `<p class="sub">${esc(t("No suggestion yet. Enter a working weight to start."))}</p>`;
  if (s.source === "basic") {
    return `<p class="notice"><strong>${esc(t("Begin at the basics"))}</strong> ${esc(t("Enter a weight you know, or do the initial test."))}</p>${basic ? `<p class="sub">${esc(basic)}</p>` : ""}`;
  }
  const weight = loadText(s.weight_kg);
  return `<p><strong>${esc(t("Starts at {weight} for {reps} reps", { weight, reps: s.reps }))}</strong>${s.estimate ? ` <span class="sub">${esc(t("estimate"))}</span>` : ""}</p><p class="sub">${esc(sourceText(s.source))}${s.from_date ? ` ${esc(userDate(s.from_date))}` : ""}</p>`;
}

function listHtml(data) {
  const given = data.exercises.filter((e) => e.entries.length);
  if (!given.length) return `<p class="sub">${esc(t("No working weights entered yet."))}</p>`;
  return given.map((e) => `<section class="strength-baseline-exercise" aria-labelledby="sb-${esc(e.id)}"><h3 id="sb-${esc(e.id)}">${esc(e.name)}</h3>
    <ul class="strength-baseline-entries">${e.entries.map((x) => `<li>${esc(entryText(x))}${x.note ? ` <span class="sub">${esc(x.note)}</span>` : ""}</li>`).join("")}</ul></section>`).join("");
}

function suggestionsHtml(data) {
  const rows = data.exercises.filter((e) => e.suggestion && e.suggestion.source !== "basic");
  if (!rows.length) return "";
  return `<details class="collapsible" name="strength-baseline" data-strength-suggestions><summary>${esc(t("What each exercise starts from"))}</summary>
    <ul class="strength-baseline-entries">${rows.map((e) => `<li><strong>${esc(e.name)}</strong>: ${esc(loadText(e.suggestion.weight_kg))} × ${e.suggestion.reps} <span class="sub">${esc(sourceText(e.suggestion.source))}</span></li>`).join("")}</ul></details>`;
}

function optionsHtml(data) {
  const group = (label, items) => (items.length ? `<optgroup label="${esc(label)}">${items.map((e) => `<option value="${esc(e.id)}">${esc(e.name)}</option>`).join("")}</optgroup>` : "");
  return group(t("With extra weight"), data.exercises.filter((e) => e.loaded)) + group(t("Other exercises"), data.exercises.filter((e) => !e.loaded));
}

/** Mount the card's body into `host`. `today` is the page's date (an ISO day). */
export async function mountStrengthBaseline(host, { today = isoDay(new Date()), stale = () => false } = {}) {
  let data;
  try {
    data = (await get("strength/baselines")).data;
  } catch (error) {
    if (!stale() && host.isConnected) host.innerHTML = `<p class="notice error" role="alert">${esc(t("This part could not load"))}: ${esc(error.message)}</p>`;
    return;
  }
  if (stale() || !host.isConnected) return;
  host.innerHTML = `<form class="strength-baseline-form" novalidate>
      <div class="settings-grid">
        ${field("sb-exercise", t("Exercise"), `<select class="btn" id="sb-exercise" name="exercise">${optionsHtml(data)}</select>`)}
        ${field("sb-weight", t("Weight in kg"), `<input class="btn" id="sb-weight" name="weight" type="text" inputmode="decimal" autocomplete="off" aria-describedby="sb-weight-hint">`, t("The weight you can lift for the reps below."))}
        <div class="settings-field"><label class="check"><input type="checkbox" name="bodyweight"> ${esc(t("Bodyweight, no extra weight"))}</label></div>
        ${field("sb-reps", t("Reps"), `<input class="btn" id="sb-reps" name="reps" type="number" inputmode="numeric" min="1" max="30" step="1">`)}
        ${field("sb-scale", t("How hard it felt"), `<select class="btn" id="sb-scale" name="scale"><option value="rpe">${esc(t("RPE, 1 to 10"))}</option><option value="rir">${esc(t("Reps in reserve"))}</option></select>`)}
        ${field("sb-felt", t("Value"), `<input class="btn" id="sb-felt" name="felt" type="text" inputmode="decimal" autocomplete="off" aria-describedby="sb-felt-hint">`, t("Leave empty if you do not know."))}
        ${field("sb-date", t("Date"), `<input class="btn" id="sb-date" name="lifted_on" type="date" value="${esc(today)}" max="${esc(today)}">`)}
        ${field("sb-note", t("Note"), `<input class="btn" id="sb-note" name="note" type="text" autocomplete="off" maxlength="200">`)}
      </div>
      <div class="zones-actions"><button class="btn primary" type="submit">${esc(t("Save"))}</button></div>
      <p class="notice error" data-sb-error role="alert" hidden></p>
      <p class="sub" data-sb-status role="status" aria-live="polite"></p>
    </form>
    <div data-sb-suggestion aria-live="polite"></div>
    <h3>${esc(t("Earlier entries"))}</h3>
    <div data-sb-list></div>
    <div data-sb-all></div>`;
  const form = host.querySelector("form");
  const error = host.querySelector("[data-sb-error]");
  const status = host.querySelector("[data-sb-status]");
  const weight = form.elements.weight;
  const felt = form.elements.felt;
  const scale = form.elements.scale;
  const paint = () => {
    const chosen = data.exercises.find((e) => e.id === form.elements.exercise.value);
    host.querySelector("[data-sb-suggestion]").innerHTML = suggestionHtml(chosen, data.basic);
    host.querySelector("[data-sb-list]").innerHTML = listHtml(data);
    host.querySelector("[data-sb-all]").innerHTML = suggestionsHtml(data);
  };
  const hint = () => { host.querySelector("#sb-felt-hint").textContent = scale.value === "rpe" ? t("1 is very easy, 10 is nothing left. Leave empty if you do not know.") : t("How many more reps you could have done. Leave empty if you do not know."); };
  form.elements.bodyweight.addEventListener("change", (event) => { weight.disabled = event.target.checked; if (event.target.checked) weight.value = ""; });
  form.elements.exercise.addEventListener("change", paint);
  scale.addEventListener("change", hint);
  hint();
  paint();
  const number_ = (text) => (String(text).trim() === "" ? null : Number(String(text).trim().replace(",", ".")));
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const kg = form.elements.bodyweight.checked ? null : number_(weight.value);
    const reps = number_(form.elements.reps.value);
    const value = number_(felt.value);
    const problem = (!form.elements.bodyweight.checked && !(kg > 0))
      ? [weight, t("Enter the weight in kg, or tick bodyweight.")]
      : !Number.isInteger(reps) || reps < 1 || reps > 30
        ? [form.elements.reps, t("Enter the reps, a whole number from 1 to 30.")]
        : value !== null && !Number.isFinite(value)
          ? [felt, t("Enter a number, or leave it empty.")]
          : null;
    if (problem) {
      error.hidden = false;
      error.textContent = problem[1];
      problem[0].focus();
      return;
    }
    error.hidden = true;
    const submit = form.querySelector("[type=submit]");
    submit.disabled = true;
    try {
      data = (await post("strength/baselines", {
        exercise: form.elements.exercise.value,
        weight_kg: kg,
        reps,
        rpe: scale.value === "rpe" ? value : null,
        rir: scale.value === "rir" ? value : null,
        lifted_on: form.elements.lifted_on.value || null,
        note: form.elements.note.value.trim() || null,
      })).data;
      weight.value = "";
      form.elements.reps.value = "";
      felt.value = "";
      form.elements.note.value = "";
      paint();
      status.textContent = t("Saved.");
    } catch (problem_) {
      error.hidden = false;
      error.textContent = t("Not saved: {error}", { error: problem_.message });
    } finally {
      submit.disabled = false;
    }
  });
}
