// Starting weights (#457, replacing the #448 form): a compact list of the loaded exercises you
// actually do (in the sessions of the next four weeks or done in the last three months), one
// row each with the weight and reps it starts from, its max and the source as a quiet icon.
// Rows still waiting on you (an estimate, or nothing yet) come first; one tap on the tick says
// "looks right" and makes the value your own entry. Tapping a row opens a small sheet (a side
// panel on a wide screen) to correct the weight, the reps, how hard it was and the max. Typed
// fields save only with the Save button; the list is redrawn after a save, never while a field
// is being typed in. Used by Training → Zones & thresholds.
import { sidePanelFits } from "./side_panel.js";
import { summarySpan } from "./accordion.js";
import { get, post } from "./api.js";
import { dropUnsaved, fillForm, keepUnsaved, offerRestore, snapshotOf, storedUnsaved } from "./dirty_forms.js";
import { esc, fromInput, inputQuestion, inputText, inputUnit, number, parseDecimal, userDate } from "./format.js";
import { t } from "./i18n.js";
import { chipText, loadText, sourceText } from "./strength_source.js";

// Shapes after Lucide (ISC licence), inline SVG.
const SHAPES = {
  clock: '<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>',
  history: '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l4 2"/>',
  sparkle: '<path d="M12 3l1.9 5.8L20 11l-6.1 2.2L12 19l-1.9-5.8L4 11l6.1-2.2z"/>',
  person: '<circle cx="12" cy="8" r="5"/><path d="M20 21a8 8 0 0 0-16 0"/>',
  flask: '<path d="M10 2v7.527a2 2 0 0 1-.211.896L4.72 20.55a1 1 0 0 0 .9 1.45h12.76a1 1 0 0 0 .9-1.45l-5.069-10.127A2 2 0 0 1 14 9.527V2"/><path d="M8.5 2h7M7 16h10"/>',
  target: '<circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/>',
  help: '<circle cx="12" cy="12" r="10"/><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3M12 17h.01"/>',
  tick: '<path d="M20 6 9 17l-5-5"/>',
};
const ICON_OF = { recent: "clock", older: "history", related: "sparkle", estimate: "sparkle", baseline: "person", test: "flask", max: "target", basic: "help" };
// How many more reps could you have done: the answer's middle, as reps in reserve.
const HOW_HARD = [
  { id: "hard", rir: 0.5, label: "0 to 1" },
  { id: "medium", rir: 2.5, label: "2 to 3" },
  { id: "easy", rir: 4, label: "4 or more" },
];

const svg = (name, size = 16) => `<svg class="ds-i" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">${SHAPES[name]}</svg>`;

/** The source as a small icon with its name for a screen reader and as a tooltip. */
export function sourceIcon(source) {
  const name = chipText(source);
  return `<span class="sw-src" data-source="${esc(source)}" role="img" aria-label="${esc(name)}" title="${esc(name)}">${svg(ICON_OF[source] || "help")}</span>`;
}

/** "16 kg × 10", "bodyweight × 10", or "No weight yet" for a row that has none. */
export function loadLine(row) {
  if (row.weight_kg === null && row.source === "basic") return t("No weight yet");
  return `${loadText(row.weight_kg)} × ${row.reps}`;
}

// Lifted without weight; not a row without one because the lightest you have is too heavy.
const isBodyweight = (row) => row.weight_kg === null && row.source !== "basic" && !row.too_heavy;

/** The one line why of a row, in plain words. */
export function whyText(row) {
  if (row.too_heavy) return t("Your lightest weight is still too heavy for this, so without weight for now.");
  if (row.source === "related") return t("Estimated from your {name}, on the low side.", { name: (row.from_exercise || "").toLowerCase() });
  if (row.source === "estimate" && row.note) return row.note;
  const base = sourceText(row.source);
  return row.from_date && ["recent", "older", "baseline", "test", "max"].includes(row.source) ? `${base} ${userDate(row.from_date)}` : base;
}

function rowHtml(row) {
  const name = esc(row.name);
  const max = row.max ? `<span class="sw-max sub">${esc(t("Max {weight}", { weight: loadText(row.max.kg) }))}</span>` : "";
  const tick = row.waiting && row.weight_kg !== null
    ? `<button class="btn sw-tick" type="button" data-confirm="${esc(row.id)}" aria-label="${esc(t("Looks right: {name}", { name: row.name }))}" title="${esc(t("Looks right"))}">${svg("tick", 20)}</button>`
    : "";
  return `<li class="sw-item" data-exercise="${esc(row.id)}"${row.waiting ? " data-waiting" : ""}>
    <button class="sw-row" type="button" data-open="${esc(row.id)}" aria-haspopup="dialog">
      <span class="sw-name">${name}</span>
      <span class="sw-load">${esc(loadLine(row))}</span>
      ${max}
      ${sourceIcon(row.source)}
    </button>${tick}</li>`;
}

function listHtml(data) {
  const waiting = data.exercises.filter((row) => row.waiting);
  const known = data.exercises.filter((row) => !row.waiting);
  const list = (rows, label) => (rows.length ? `<ul class="sw-list plain" aria-label="${esc(label)}">${rows.map(rowHtml).join("")}</ul>` : "");
  return `${list(waiting, t("To check"))}${list(known, t("Known"))}`;
}

function testHtml(test) {
  if (!test?.exercises?.length) return "";
  return `<details class="collapsible sw-test" name="sw-test"><summary><span>${esc(t("Initial test"))}</span> ${summarySpan(test.exercises.map((item) => item.name).join(", "))}</summary>
    <p>${esc(test.text)}</p><p class="sub">${esc(t("Exercises: {names}", { names: test.exercises.map((item) => item.name).join(", ") }))}</p>
    <p class="zones-actions"><button class="btn" type="button" data-plan-test>${esc(t("Plan the initial test"))}</button></p></details>`;
}

// The chat with the request written out, not sent (as the calendar's AI coach line does).
async function askCoach(text, opener) {
  const { openChat } = await import("./chat.js");
  await openChat(opener);
  const input = document.getElementById("chat-input");
  if (!input || input.closest("[hidden]")) return; // no AI coach yet: the chat says how to set one up
  input.value = text;
  input.dispatchEvent(new Event("input", { bubbles: true }));
  input.focus();
  input.setSelectionRange(input.value.length, input.value.length);
}

function historyHtml(row) {
  if (!row.history?.length) return `<p class="sub">${esc(t("Nothing yet."))}</p>`;
  const basis = { session: t("session"), baseline: t("your entry"), test: t("initial test"), max: t("max"), estimate: t("estimate") };
  return `<ul class="sw-history plain">${row.history.map((x) => {
    const line = x.basis === "max" ? t("Max {weight}", { weight: loadText(x.weight_kg) }) : x.reps_known === false ? loadText(x.weight_kg) : `${loadText(x.weight_kg)} × ${x.reps}`;
    return `<li>${esc([line, basis[x.basis] || x.basis, userDate(x.date)].join(" · "))}${x.note ? ` <span class="sub">${esc(x.note)}</span>` : ""}</li>`;
  }).join("")}</ul>`;
}

function sheetHtml(row, test) {
  const hard = HOW_HARD.map((h) => `<label class="item-pick"><input type="radio" name="hard" value="${h.id}"><span>${esc(t(h.label))}</span></label>`).join("");
  const max = row.max?.source === "max" ? inputText("weight", row.max.kg) : "";
  return `<form data-dirty-key="strength-baseline" class="item-sheet-form sw-form" novalidate data-hold-refresh aria-labelledby="sw-title">
    <div class="item-head">
      <button class="item-round" type="button" data-sw-close aria-label="${esc(t("Close"))}">✕</button>
      <h2 id="sw-title">${esc(row.name)}</h2><span class="item-round-gap" aria-hidden="true"></span>
    </div>
    <p class="sw-why">${esc(whyText(row))}</p>
    <div class="settings-field"><label for="sw-weight">${esc(t("Weight in {unit}", { unit: inputUnit("weight") }))}</label>
      <input class="btn" id="sw-weight" name="weight" type="text" inputmode="decimal" autocomplete="off" value="${esc(inputText("weight", row.weight_kg))}"${isBodyweight(row) ? " disabled" : ""}></div>
    <div class="settings-field"><label class="check"><input type="checkbox" name="bodyweight"${isBodyweight(row) ? " checked" : ""}> ${esc(t("Bodyweight, no extra weight"))}</label></div>
    <div class="settings-field"><label for="sw-reps">${esc(t("Reps"))}</label>
      <input class="btn" id="sw-reps" name="reps" type="number" inputmode="numeric" min="1" max="30" step="1" value="${esc(row.reps)}"></div>
    <fieldset class="settings-field sw-hard"><legend>${esc(t("More reps possible?"))} <span class="sub">${esc(t("optional"))}</span></legend>
      <div class="item-picks">${hard}</div></fieldset>
    <div class="settings-field"><label for="sw-max">${esc(t("Max (1RM) in {unit}", { unit: inputUnit("weight") }))} <span class="sub">${esc(t("optional"))}</span></label>
      <input class="btn" id="sw-max" name="max" type="text" inputmode="decimal" autocomplete="off" value="${esc(max)}" aria-describedby="sw-max-hint">
      <p class="sub" id="sw-max-hint">${esc(row.max && row.max.source !== "max" ? t("Now an estimate of {weight}. Enter the max you know.", { weight: loadText(row.max.kg) }) : t("A max you know. Your weights follow from it."))}</p></div>
    <details class="collapsible" name="sw-history"><summary>${esc(t("History"))}</summary>${historyHtml(row)}</details>
    <p class="notice error" data-sw-error role="alert" hidden></p>
    <div class="zones-actions"><button class="btn primary" type="submit">${esc(t("Save"))}</button>
      ${test?.exercises?.length ? `<button class="btn" type="button" data-plan-test>${esc(t("Plan the initial test"))}</button>` : ""}</div>
  </form>`;
}

// What is typed in the sheet stays in this tab until it is saved or closed (dirty_forms.js).
const UNSAVED = "strength-baseline";

/** Mount the card into `host` (a `section.card`). */
export async function mountStrengthBaseline(host, { stale = () => false } = {}) {
  host.setAttribute("aria-labelledby", "sw-card-title");
  host.innerHTML = `<h2 id="sw-card-title">${esc(t("Starting weights"))}</h2><p class="sub" role="status">${esc(t("Loading…"))}</p>`;
  let data;
  try {
    data = (await get("strength/baselines")).data;
  } catch (error) {
    if (!stale() && host.isConnected) host.innerHTML = `<h2 id="sw-card-title">${esc(t("Starting weights"))}</h2><p class="notice error" role="alert">${esc(t("This part could not load"))}: ${esc(error.message)}</p>`;
    return;
  }
  if (stale() || !host.isConnected) return;

  // Closed by default like the sport cards beside it; a redraw after a save keeps it as it was.
  let open = false;
  host.addEventListener(
    "toggle",
    (event) => {
      if (event.target.matches?.("details.sw-body")) open = event.target.open;
    },
    true,
  );
  const draw = (status = "") => {
    const count = data.waiting
      ? t("{n} to check", { n: number(data.waiting) })
      : "";
    host.innerHTML = `<div class="sw-head"><h2 id="sw-card-title">${esc(t("Starting weights"))}</h2><span class="sub sw-count" data-sw-count>${esc(count)}</span></div>
      <details class="collapsible sw-body" name="zones-sports"${open ? " open" : ""}><summary><span>${esc(t("Exercises and initial test"))}</span> ${summarySpan(t("{n} exercises", { n: number(data.exercises.length) }))}</summary>
      <p class="sub">${esc(t("What each strength exercise starts from. Tick what looks right, or tap a row to change it."))}</p>
      ${data.exercises.length ? listHtml(data) : `<p class="sub">${esc(t("Nothing to set yet. Exercises with a weight show up here once they are in a planned session or you have done them."))}</p>`}
      ${testHtml(data.test)}</details>
      <p class="sub" data-sw-status role="status" aria-live="polite">${esc(status)}</p>`;
    offerKept();
  };
  // After a reload or logging in again: the sheet's input, offered back above the list.
  function offerKept() {
    const kept = storedUnsaved(UNSAVED);
    if (!kept || document.querySelector("dialog.sw-sheet[open]")) return;
    const row = data.exercises.find((item) => item.id === kept.id);
    if (!row) {
      dropUnsaved(UNSAVED); // this exercise is not in the list any more
      return;
    }
    const body = host.querySelector("details.sw-body");
    offerRestore(host, UNSAVED, {
      before: body,
      onRestore: () => {
        body.open = true;
        openSheet(row, host.querySelector(`[data-open="${CSS.escape(row.id)}"]`), kept.fields);
      },
      onDiscard: () => body.querySelector("summary").focus(),
    });
  }
  draw();

  const failure = (error) => t("Not saved: {error}", { error: error.message });
  const save = async (path, body, status, focusId) => {
    data = (await post(path, body)).data;
    draw(status);
    host.querySelector(`[data-open="${CSS.escape(focusId)}"]`)?.focus();
  };

  host.addEventListener("click", async (event) => {
    const confirm = event.target.closest("[data-confirm]");
    if (confirm) {
      const id = confirm.dataset.confirm;
      confirm.disabled = true;
      try {
        data = (await post("strength/baselines/confirm", { exercise: id })).data;
        draw(t("Saved."));
        (host.querySelector("[data-sw-count]") || host).setAttribute("tabindex", "-1");
        host.querySelector("[data-sw-count]")?.focus();
      } catch (error) {
        confirm.disabled = false;
        host.querySelector("[data-sw-status]").textContent = failure(error);
      }
      return;
    }
    const open = event.target.closest("[data-open]");
    if (open) openSheet(data.exercises.find((row) => row.id === open.dataset.open), open);
    if (event.target.closest("[data-plan-test]")) planTest(event.target.closest("[data-plan-test]"));
  });

  function planTest(opener) {
    const names = (data.test?.exercises || []).map((item) => item.name).join(", ");
    document.querySelector("dialog.sw-sheet")?.close();
    dropUnsaved(UNSAVED);
    return askCoach(t("Please plan the initial strength test for {names}: ramping sets of {reps}, up to the set with {rir} reps left.", { names, reps: data.test.reps, rir: data.test.rir }), opener);
  }

  function openSheet(row, opener, typed = null) {
    if (!row || document.querySelector("dialog.sw-sheet[open]")) return;
    const panel = sidePanelFits();
    const dialog = document.createElement("dialog");
    dialog.className = `item-sheet sw-sheet${panel ? " item-panel" : ""}`;
    dialog.setAttribute("aria-labelledby", "sw-title");
    dialog.innerHTML = sheetHtml(row, data.test);
    document.body.append(dialog);
    const form = dialog.querySelector("form");
    const error = form.querySelector("[data-sw-error]");
    const initial = { kg: row.weight_kg, reps: Number(form.elements.reps.value), bodyweight: form.elements.bodyweight.checked, max: row.max?.source === "max" ? row.max.kg : null };
    let gone = false;
    const cleanup = () => {
      if (gone) return;
      gone = true;
      dialog.remove();
      if (!document.querySelector("dialog.sw-sheet[open]")) document.body.classList.remove("item-panel-open");
    };
    const close = () => {
      dropUnsaved(UNSAVED);
      if (dialog.open) dialog.close();
      cleanup();
      if (opener?.isConnected) opener.focus();
    };
    dialog.addEventListener("close", cleanup);
    dialog.addEventListener("cancel", (event) => { event.preventDefault(); close(); });
    dialog.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && !dialog.matches(":modal")) { event.preventDefault(); close(); }
    });
    form.querySelector("[data-sw-close]").addEventListener("click", close);
    form.elements.bodyweight.addEventListener("change", (event) => {
      form.elements.weight.disabled = event.target.checked;
      if (event.target.checked) form.elements.weight.value = "";
    });
    if (typed) {
      fillForm(form, typed);
      form.elements.weight.disabled = form.elements.bodyweight.checked;
    }
    const keep = () => keepUnsaved(UNSAVED, { id: row.id, fields: snapshotOf(form) });
    form.addEventListener("input", keep);
    form.addEventListener("change", keep);
    form.addEventListener("click", (event) => {
      if (event.target.closest("[data-plan-test]")) planTest(event.target.closest("[data-plan-test]"));
    });
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const bodyweight = form.elements.bodyweight.checked;
      const kg = bodyweight ? null : fromInput("weight", form.elements.weight.value, row.weight_kg);
      const reps = parseDecimal(form.elements.reps.value);
      const max = fromInput("weight", form.elements.max.value, initial.max);
      const hard = HOW_HARD.find((h) => h.id === form.elements.hard.value);
      const hasWeight = bodyweight || (kg !== null && kg > 0);
      const problem = !hasWeight && max === null
        ? [form.elements.weight, inputQuestion("weight", form.elements.weight.value) || t("Enter the weight in {unit}, or tick bodyweight.", { unit: inputUnit("weight") })]
        : kg !== null && !(kg > 0)
          ? [form.elements.weight, inputQuestion("weight", form.elements.weight.value) || t("Enter the weight in {unit}, or tick bodyweight.", { unit: inputUnit("weight") })]
          : hasWeight && (!Number.isInteger(reps) || reps < 1 || reps > 30)
            ? [form.elements.reps, t("Enter the reps, a whole number from 1 to 30.")]
            : max !== null && !(max > 0)
              ? [form.elements.max, inputQuestion("weight", form.elements.max.value) || t("Enter the max in {unit}, or leave it empty.", { unit: inputUnit("weight") })]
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
        const maxChanged = max !== null && max !== initial.max;
        const changed = kg !== initial.kg || reps !== initial.reps || bodyweight !== initial.bodyweight || Boolean(hard);
        // A max alone changes the weights (they follow from it); the working weight is saved
        // when it was changed, or when it is all there is.
        if (hasWeight && (changed || !maxChanged)) {
          data = (await post("strength/baselines", { exercise: row.id, weight_kg: kg, reps, rir: hard ? hard.rir : null })).data;
        }
        if (maxChanged) data = (await post("strength/baselines", { exercise: row.id, weight_kg: max, basis: "max" })).data;
        close();
        draw(t("Saved."));
        host.querySelector(`[data-open="${CSS.escape(row.id)}"]`)?.focus();
      } catch (problem_) {
        error.hidden = false;
        error.textContent = failure(problem_);
        submit.disabled = false;
      }
    });
    if (panel) {
      const head = document.querySelector("header.top");
      document.documentElement.style.setProperty("--item-panel-top", `${head ? head.offsetHeight : 0}px`);
      dialog.show();
      document.body.classList.add("item-panel-open");
    } else dialog.showModal();
    form.elements.weight.disabled ? form.elements.reps.focus() : form.elements.weight.focus();
  }
}
