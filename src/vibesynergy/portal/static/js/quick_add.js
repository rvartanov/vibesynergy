// Quick add (the + in the header): say it first. One text line ("Say what you did or plan")
// goes to the same AI parser as Today's say-it box (today_say.js) and opens a "Check and
// save" card; below it the plain ways stay: a measurement (weight, blood pressure), the morning
// check-in and the four calendar types as chips (training, note, race or event: the item
// sheet; activity: a small form). Without an AI coach, or over its budget, the line is greyed
// with its reason and a link to Settings, AI coach; the rest works as before and the AI never
// blocks. Typed fields have an explicit Save; what is saved says so, with Undo.
import { get, post } from "./api.js";
import { readSizeFields, sizeFieldsHtml, sizesText } from "./body_sizes.js";
import { MINUTES, distanceUnit, esc, fromInput, inputQuestion, isNum, number, parseClock, parseDecimal, shortDay, typedNumber, weight, weightUnit } from "./format.js";
import { dropUnsaved, fillForm, keepUnsaved, snapshotOf, storedUnsaved } from "./dirty_forms.js";
import { N, t } from "./i18n.js";
import { mountSay } from "./today_say.js";

const ITEM_TYPES = [
  ["workout", N("Training"), N("A workout you plan yourself")],
  ["other", N("Note"), N("A reminder or remark on a day in your calendar")],
  ["race", N("Race or event"), N("A race, a camp or a day you are not available")],
  ["activity", N("Activity"), N("Something you already did, added by hand")],
];

/** The day quick add starts on: the day picked in the calendar or the day page you are on,
 * else today. `hash` is the page's address. */
export function startDay(hash, today) {
  const text = String(hash || "");
  const picked = /^#\/schedule\?.*\bdate=(\d{4}-\d{2}-\d{2})/.exec(text) || /^#\/dashboard\/(\d{4}-\d{2}-\d{2})/.exec(text);
  return picked ? picked[1] : today;
}

function choice(action, title, hint) {
  return `<li><button class="quick-choice" type="button" data-quick="${action}"><span class="quick-choice-t">${esc(t(title))}</span><span class="quick-choice-h">${esc(t(hint))}</span></button></li>`;
}

const AI_SETTINGS = "#/coach/settings";

/** Draw quick add in `body`. `ctx`: `today`, `ai` (an AI coach is set up), `close()` (the
 * dialog), `checkin(el)` (mounts the check-in), `itemSaved(day)`, `opener`. With `only`
 * ("measurement" or "activity") just that form, as under an answer in the chat: no menu, the
 * focus stays where it is, and what is typed comes back when the form is drawn again. `key`
 * keeps its ids apart. `again` ({ form, values }) opens that form with what was typed. */
export async function mountQuickAdd(body, ctx) {
  const { dayChip, timeChip } = await import("./calendar_item.js");
  const { only = null, key = "quick" } = ctx;
  let restoring = false; // half put back is not what was typed
  const day = only ? ctx.today : startDay(location.hash, ctx.today);
  const show = (html, bind) => {
    body.innerHTML = html;
    bind?.(body);
    body.querySelector("[data-quick-back]")?.addEventListener("click", menu);
    if (!only) body.querySelector("textarea, input, select, button.quick-choice")?.focus();
  };
  const back = only ? "" : `<p class="quick-back"><button class="btn" type="button" data-quick-back>${esc(t("Back to the menu"))}</button></p>`;

  // The diary's choices (body parts, sides) feed the card's complaint fields; without them the
  // line is left out and the plain ways below it are all there is.
  let sayChoices;
  async function choicesOf() {
    if (sayChoices === undefined) {
      try {
        sayChoices = (await get("diary", { period: "last_7d" })).data.choices;
      } catch {
        sayChoices = null;
      }
    }
    return sayChoices;
  }

  async function menu() {
    const choices = await choicesOf();
    show(
      `${choices ? '<div class="say-it quick-say" data-quick-say></div>' : ""}
      <ul class="quick-menu" aria-label="${esc(t("Quick add"))}">
        ${choice("measure", N("Measurement"), N("Weight, blood pressure, girths or skinfolds"))}
        ${choice("checkin", N("Morning check-in"), N("How you slept and feel"))}
      </ul>
      <p class="actions quick-types" role="group" aria-label="${esc(t("What do you want to add?"))}">${ITEM_TYPES.map(
        ([type, title]) => `<button class="btn" type="button" data-quick="${type}">${esc(t(title))}</button>`,
      ).join("")}</p>
      <p class="sub ok-text" role="status" aria-live="polite" data-quick-said></p>`,
      (el) => {
        for (const button of el.querySelectorAll("[data-quick]")) {
          button.addEventListener("click", () => {
            const action = button.dataset.quick;
            if (action === "measure") measurement();
            else if (action === "checkin") checkin();
            else if (action === "activity") activity();
            else openSheet(action);
          });
        }
        if (choices) mountLine(el, choices);
      },
    );
  }

  // What was saved from the line is said back with Undo, as after the plain forms.
  async function mountLine(el, choices) {
    const said = el.querySelector("[data-quick-said]");
    const { patternFieldsHtml, patternValues } = await import("./quicklog.js");
    mountSay(el.querySelector("[data-quick-say]"), {
      choices,
      today: ctx.today,
      day,
      ai: ctx.ai,
      id: "qa",
      chips: false,
      label: t("Say what you did or plan"),
      placeholder: t("e.g. Easy run on Tuesday, or: race on 14 June"),
      submit: t("Send"),
      settingsHref: AI_SETTINGS,
      pattern: { html: patternFieldsHtml, values: patternValues },
      onSaved: (message, undo) => {
        said.textContent = message;
        window.dispatchEvent(new CustomEvent("vibesynergy-diary-changed"));
        if (!undo) return;
        said.append(" ");
        const button = document.createElement("button");
        button.type = "button";
        button.className = "btn small";
        button.textContent = undo.label;
        button.addEventListener("click", async () => {
          button.disabled = true;
          try {
            await undo.run();
            said.textContent = undo.done;
            window.dispatchEvent(new CustomEvent("vibesynergy-diary-changed"));
          } catch (problem) {
            said.textContent = t("Not saved: {error}", { error: problem.message });
          }
        });
        said.append(button);
      },
    });
    el.querySelector("[data-quick-say] textarea")?.focus();
  }

  async function checkin() {
    show(`${back}<div data-quick-checkin><p class="sub" role="status">${esc(t("Loading…"))}</p></div>`);
    const slot = body.querySelector("[data-quick-checkin]");
    try {
      await ctx.checkin(slot);
      if (!slot.isConnected) return;
      slot.querySelector(".ql-dot")?.focus();
    } catch (error) {
      slot.innerHTML = `<p class="notice error" role="alert">${esc(t(error.message || "This part could not load right now."))}</p>`;
    }
  }

  // Training, note and race or event open the item sheet in its create mode, on the day.
  async function openSheet(type) {
    ctx.close();
    const { openItemSheet } = await import("./calendar_item.js");
    const options = type === "race" ? { race: true } : { kind: type };
    openItemSheet({ ...options, date: day, fixedType: true, opener: ctx.opener, done: () => ctx.itemSaved(day) });
  }

  // A form with an explicit Save; after it the entry is said back with Undo.
  function form(title, fields, save, { name, sayOf }) {
    show(
      `${back}<form data-dirty-key="quick-add"${only ? "" : ` data-quick-form="${name}"`} class="quick-form" novalidate><h3 class="quick-sub">${esc(t(title))}</h3>${fields}
        <p class="notice warning" data-quick-error role="alert" hidden></p>
        <div class="settings-save"><button class="btn primary" type="submit">${esc(t("Save"))}</button></div>
        <p class="sub" data-quick-said role="status" aria-live="polite"></p></form>`,
      (el) => {
        const formEl = el.querySelector("form");
        const error = formEl.querySelector("[data-quick-error]");
        const said = formEl.querySelector("[data-quick-said]");
        for (const input of formEl.querySelectorAll('input[type="date"]')) {
          input.addEventListener("input", () => {
            const shown = formEl.querySelector(`[data-day-shown="${input.name}"]`);
            if (shown) shown.textContent = input.value ? shortDay(input.value) : "";
          });
        }
        // What is stored is not stored again: Save is off until something changes.
        const button = formEl.querySelector('[type="submit"]');
        let busy = false;
        let stored = null;
        const holds = () => JSON.stringify(snapshotOf(formEl));
        const offer = () => { button.disabled = busy || stored === holds(); };
        formEl.addEventListener("input", offer);
        formEl.addEventListener("change", offer);
        formEl.addEventListener("submit", async (event) => {
          event.preventDefault();
          if (busy || stored === holds()) return;
          error.hidden = true;
          let sent;
          try {
            sent = save(formEl);
          } catch (problem) {
            error.textContent = problem.message;
            error.hidden = false;
            return;
          }
          const pressed = document.activeElement === button;
          const sending = holds();
          busy = true;
          offer(); // takes the focus off the button
          let next = button;
          try {
            const reply = await sent.send();
            stored = sending;
            if (only) dropUnsaved(`chat-${only}`);
            said.innerHTML = `${esc(sayOf(reply.data))} <button class="btn small" type="button" data-quick-undo="${esc(reply.data.id)}">${esc(t("Undo"))}</button>`;
            next = said.querySelector("[data-quick-undo]");
            window.dispatchEvent(new CustomEvent("vibesynergy-diary-changed"));
          } catch (problem) {
            error.textContent = t(problem.message || "Could not save.");
            error.hidden = false;
            next = formEl.elements[problem.values?.field] || button;
          } finally {
            busy = false;
            offer();
            if (pressed && [null, document.body, button].includes(document.activeElement)) next.focus();
          }
        });
        if (only) {
          const keep = () => restoring || keepUnsaved(`chat-${only}`, snapshotOf(formEl));
          formEl.addEventListener("input", keep);
          formEl.addEventListener("change", keep);
        }
        said.addEventListener("click", async (event) => {
          const undo = event.target.closest("[data-quick-undo]");
          if (!undo) return;
          undo.disabled = true;
          try {
            await post("manual/undo", { id: undo.dataset.quickUndo });
            said.textContent = t("Removed again.");
            stored = null;
            offer();
            button.focus(); // the Undo button is gone
            window.dispatchEvent(new CustomEvent("vibesynergy-diary-changed"));
          } catch (problem) {
            said.textContent = t(problem.message || "Could not save.");
          }
        });
      },
    );
  }

  const when = () => `<div class="quick-row"><span class="item-k">${esc(t("Date"))}</span>${dayChip("date", day, t("Date"))}</div>
    <label class="quick-row" for="${key}-time"><span class="item-k">${esc(t("Time (optional)"))}</span>${timeChip("time", "", t("Time (optional)")).replace("<input ", `<input id="${key}-time" `)}</label>`;
  const dayAndTime = (formEl) => {
    const date = formEl.elements.date.value;
    if (!date) throw new Error(t("Choose a date."));
    const text = formEl.elements.time.value.trim();
    const minutes = text ? parseClock(text) : null;
    if (text && minutes === null) throw new Error(t("Give the time like 07:30."));
    return { date, time: minutes === null ? null : `${String(Math.floor(minutes / 60)).padStart(2, "0")}:${String(minutes % 60).padStart(2, "0")}` };
  };

  function measurement() {
    const unit = weightUnit();
    let sizes = null;
    // The fields for the places need the places measured before; read when they are asked for.
    // Asked for again while they load: the same load, so nothing typed is drawn over.
    let loading = null;
    const showSizes = (slot) => (loading ??= readSizes(slot).finally(() => {
      if (!sizes) loading = null; // failed: the next choice tries again
    }));
    const readSizes = async (slot) => {
      slot.innerHTML = `<p class="sub" role="status">${esc(t("Loading…"))}</p>`;
      try {
        const reply = await get("body", { period: "last_7d" });
        slot.innerHTML = sizeFieldsHtml(reply.data.sizes, key);
        sizes = reply.data.sizes;
      } catch (problem) {
        slot.innerHTML = `<p class="notice error" role="alert">${esc(t(problem.message || "This part could not load right now."))}</p>`;
      }
    };
    form(
      N("Measurement"),
      `<fieldset class="item-seg"><legend class="visually-hidden">${esc(t("Type"))}</legend>
        <label><input type="radio" name="quick_kind" value="weight" checked><span>${esc(t("Weight"))}</span></label>
        <label><input type="radio" name="quick_kind" value="pressure"><span>${esc(t("Blood pressure"))}</span></label>
        <label><input type="radio" name="quick_kind" value="sizes"><span>${esc(t("Girth"))}</span></label></fieldset>
        <div data-quick-kind="weight"><label class="quick-row" for="${key}-kg"><span class="item-k">${esc(t("Weight"))} (${esc(unit)})</span><input class="item-chip" id="${key}-kg" name="kg" inputmode="decimal" autocomplete="off" maxlength="7"></label></div>
        <div data-quick-kind="pressure" hidden>
          <label class="quick-row" for="${key}-sys"><span class="item-k">${esc(t("Upper pressure (systolic)"))}</span><input class="item-chip" id="${key}-sys" name="systolic" inputmode="numeric" autocomplete="off" maxlength="3"></label>
          <label class="quick-row" for="${key}-dia"><span class="item-k">${esc(t("Lower pressure (diastolic)"))}</span><input class="item-chip" id="${key}-dia" name="diastolic" inputmode="numeric" autocomplete="off" maxlength="3"></label>
          <label class="quick-row" for="${key}-pulse"><span class="item-k">${esc(t("Pulse (optional)"))}</span><input class="item-chip" id="${key}-pulse" name="pulse" inputmode="numeric" autocomplete="off" maxlength="3"></label></div>
        <div data-quick-kind="sizes" hidden></div>
        ${when()}`,
      (formEl) => {
        const { date, time } = dayAndTime(formEl);
        if (formEl.elements.quick_kind.value === "pressure") {
          const body = { date, time, systolic: parseDecimal(formEl.elements.systolic.value), diastolic: parseDecimal(formEl.elements.diastolic.value), pulse: parseDecimal(formEl.elements.pulse.value) };
          if (!isNum(body.systolic) || !isNum(body.diastolic) || !formEl.elements.systolic.value.trim() || !formEl.elements.diastolic.value.trim()) throw new Error(t("Fill in both pressures."));
          return { send: () => post("manual/blood-pressure", body) };
        }
        if (formEl.elements.quick_kind.value === "sizes") {
          if (!sizes) throw new Error(t("Loading…"));
          const values = readSizeFields(formEl, sizes);
          return { send: () => post("manual/sizes", { date, time, values }) };
        }
        const kg = fromInput("weight", formEl.elements.kg.value);
        if (!isNum(kg) || kg <= 0) throw new Error(inputQuestion("weight", formEl.elements.kg.value) || t("Fill in your weight."));
        return { send: () => post("manual/weight", { date, time, kg: Math.round(kg * 100) / 100 }) };
      },
      {
        name: "measurement",
        sayOf: (saved) =>
          saved.kind === "sizes"
            ? t("Saved: {value}.", { value: sizesText(saved.values) })
            : saved.kind === "weight"
            ? t("Saved: {value}.", { value: weight(saved.kg) })
            : t("Saved: {value}.", { value: `${number(saved.systolic)}/${number(saved.diastolic)} mmHg` }),
      },
    );
    for (const radio of body.querySelectorAll('[name="quick_kind"]')) {
      radio.addEventListener("change", () => {
        for (const group of body.querySelectorAll("[data-quick-kind]")) group.hidden = group.dataset.quickKind !== radio.value;
        if (radio.value === "sizes") showSizes(body.querySelector('[data-quick-kind="sizes"]'));
      });
    }
    return async (typed) => {
      const chosen = body.querySelector('[name="quick_kind"]:checked');
      chosen.dispatchEvent(new Event("change"));
      if (chosen.value !== "sizes") return;
      await showSizes(body.querySelector('[data-quick-kind="sizes"]'));
      fillForm(body.querySelector("form"), typed);
    };
  }

  async function activity() {
    const { SPORT_LABELS, sportName } = await import("./calendar_sport.js");
    const sports = Object.keys(SPORT_LABELS).filter((s) => s !== "multisport");
    const unit = distanceUnit();
    form(
      N("Activity"),
      `<label class="quick-row" for="${key}-name"><span class="item-k">${esc(t("Title"))}</span><input class="item-chip" id="${key}-name" name="name" maxlength="200" autocomplete="off"></label>
       <label class="quick-row" for="${key}-sport"><span class="item-k">${esc(t("Sport"))}</span><select class="item-select" id="${key}-sport" name="sport">${sports.map((s) => `<option value="${esc(s)}">${esc(sportName(s))}</option>`).join("")}</select></label>
       ${when()}
       <label class="quick-row" for="${key}-min"><span class="item-k">${esc(t("Minutes"))}</span><input class="item-chip" id="${key}-min" name="minutes" inputmode="numeric" autocomplete="off" maxlength="4" required></label>
       <label class="quick-row" for="${key}-dist"><span class="item-k">${esc(t("Distance (optional)"))} (${esc(unit)})</span><input class="item-chip" id="${key}-dist" name="distance" inputmode="decimal" autocomplete="off" maxlength="7"></label>`,
      (formEl) => {
        const { date, time } = dayAndTime(formEl);
        const minutes = typedNumber(formEl.elements.minutes.value, MINUTES);
        if (!isNum(minutes) || minutes <= 0) throw new Error(t("Fill in how many minutes."));
        const typed = formEl.elements.distance.value.trim();
        const distance = fromInput("distance", typed);
        if (typed && (!isNum(distance) || distance < 0)) throw new Error(inputQuestion("distance", typed) || t("Give the distance as a number."));
        return {
          send: () =>
            post("manual/activity", {
              date,
              time,
              sport: formEl.elements.sport.value,
              name: formEl.elements.name.value.trim(),
              minutes,
              distance_km: distance === null ? null : Math.round(distance) / 1000,
            }),
        };
      },
      { name: "activity", sayOf: () => t("Saved: the activity is in your calendar.") },
    );
  }

  const which = only || ctx.again?.form;
  if (!which) return menu();
  const typed = only ? storedUnsaved(`chat-${only}`) : ctx.again.values;
  const again = await (which === "activity" ? activity() : measurement());
  if (!typed) return;
  restoring = true;
  fillForm(body.querySelector("form"), typed);
  await again?.(typed);
  restoring = false;
}
