// Quick add (the + in the header): a short menu of what people add most often. A calendar
// item (training, note, race or event: the item sheet; activity: a small form), a
// measurement (weight, blood pressure), the morning check-in, or a word to the AI coach.
// Typed fields have an explicit Save; what is saved says so, with Undo.
import { post } from "./api.js";
import { distanceUnit, esc, isNum, kgPerWeightUnit, metresPerUnit, number, parseClock, shortDay, weightUnit } from "./format.js";
import { N, t } from "./i18n.js";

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

/** Draw quick add in `body`. `ctx`: `today`, `close()` (the dialog), `openChat()`,
 * `checkin(el)` (mounts the check-in), `itemSaved(day)`, `opener`. */
export async function mountQuickAdd(body, ctx) {
  const { dayChip, timeChip } = await import("./calendar_item.js");
  const day = startDay(location.hash, ctx.today);
  const show = (html, bind) => {
    body.innerHTML = html;
    bind?.(body);
    body.querySelector("[data-quick-back]")?.addEventListener("click", menu);
    body.querySelector("input, select, button.quick-choice")?.focus();
  };
  const back = `<p class="quick-back"><button class="btn" type="button" data-quick-back>${esc(t("Back to the menu"))}</button></p>`;

  function menu() {
    show(
      `<ul class="quick-menu" aria-label="${esc(t("Quick add"))}">
        ${choice("item", N("Calendar item"), N("Training, note, race or event, or an activity"))}
        ${choice("measure", N("Measurement"), N("Weight or blood pressure"))}
        ${choice("checkin", N("Morning check-in"), N("How you slept and feel"))}
        ${choice("coach", N("Tell your AI coach"), N("Pain, a limit or anything else: say it in the chat"))}
      </ul>`,
      (el) => {
        for (const button of el.querySelectorAll("[data-quick]")) {
          button.addEventListener("click", () => ({ item: itemTypes, measure: measurement, checkin, coach })[button.dataset.quick]());
        }
      },
    );
  }

  function coach() {
    ctx.close();
    ctx.openChat();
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

  function itemTypes() {
    show(
      `${back}<h3 class="quick-sub">${esc(t("What do you want to add?"))}</h3>
      <ul class="quick-menu">${ITEM_TYPES.map(([type, title, hint]) => choice(type, title, hint)).join("")}</ul>`,
      (el) => {
        for (const button of el.querySelectorAll("[data-quick]")) {
          button.addEventListener("click", () => (button.dataset.quick === "activity" ? activity() : openSheet(button.dataset.quick)));
        }
      },
    );
  }

  // Training, note and race or event open the item sheet in its create mode, on the day.
  async function openSheet(type) {
    ctx.close();
    const { openItemSheet } = await import("./calendar_item.js");
    const options = type === "race" ? { race: true } : { kind: type };
    openItemSheet({ ...options, date: day, fixedType: true, opener: ctx.opener, done: () => ctx.itemSaved(day) });
  }

  // A form with an explicit Save; after it the entry is said back with Undo.
  function form(title, fields, save, { sayOf }) {
    show(
      `${back}<form class="quick-form" novalidate><h3 class="quick-sub">${esc(t(title))}</h3>${fields}
        <p class="notice warning" data-quick-error role="alert" hidden></p>
        <div class="settings-save"><button class="btn primary" type="submit">${esc(t("Save"))}</button></div>
        <p class="sub" data-quick-said role="status" aria-live="polite"></p></form>`,
      (el) => {
        const formEl = el.querySelector("form");
        const error = formEl.querySelector("[data-quick-error]");
        const said = formEl.querySelector("[data-quick-said]");
        for (const input of formEl.querySelectorAll('input[type="date"]')) {
          input.addEventListener("change", () => {
            const shown = formEl.querySelector(`[data-day-shown="${input.name}"]`);
            if (shown) shown.textContent = input.value ? shortDay(input.value) : "";
          });
        }
        formEl.addEventListener("submit", async (event) => {
          event.preventDefault();
          error.hidden = true;
          let sent;
          try {
            sent = save(formEl);
          } catch (problem) {
            error.textContent = problem.message;
            error.hidden = false;
            return;
          }
          const submit = formEl.querySelector('[type="submit"]');
          submit.disabled = true;
          try {
            const reply = await sent.send();
            said.innerHTML = `${esc(sayOf(reply.data))} <button class="btn small" type="button" data-quick-undo="${esc(reply.data.id)}">${esc(t("Undo"))}</button>`;
            window.dispatchEvent(new CustomEvent("vibesynergy-diary-changed"));
          } catch (problem) {
            error.textContent = t(problem.message || "Could not save.");
            error.hidden = false;
          } finally {
            submit.disabled = false;
          }
        });
        said.addEventListener("click", async (event) => {
          const undo = event.target.closest("[data-quick-undo]");
          if (!undo) return;
          undo.disabled = true;
          try {
            await post("manual/undo", { id: undo.dataset.quickUndo });
            said.textContent = t("Removed again.");
            window.dispatchEvent(new CustomEvent("vibesynergy-diary-changed"));
          } catch (problem) {
            said.textContent = t(problem.message || "Could not save.");
          }
        });
      },
    );
  }

  const when = () => `<div class="quick-row"><span class="item-k">${esc(t("Date"))}</span>${dayChip("date", day, t("Date"))}</div>
    <label class="quick-row" for="quick-time"><span class="item-k">${esc(t("Time (optional)"))}</span>${timeChip("time", "", t("Time (optional)")).replace("<input ", '<input id="quick-time" ')}</label>`;
  const dayAndTime = (formEl) => {
    const date = formEl.elements.date.value;
    if (!date) throw new Error(t("Choose a date."));
    const text = formEl.elements.time.value.trim();
    const minutes = text ? parseClock(text) : null;
    if (text && minutes === null) throw new Error(t("Give the time like 07:30."));
    return { date, time: minutes === null ? null : `${String(Math.floor(minutes / 60)).padStart(2, "0")}:${String(minutes % 60).padStart(2, "0")}` };
  };
  const num = (value) => Number(String(value).trim().replace(",", "."));

  function measurement() {
    const unit = weightUnit();
    form(
      N("Measurement"),
      `<fieldset class="item-seg"><legend class="visually-hidden">${esc(t("Type"))}</legend>
        <label><input type="radio" name="quick_kind" value="weight" checked><span>${esc(t("Weight"))}</span></label>
        <label><input type="radio" name="quick_kind" value="pressure"><span>${esc(t("Blood pressure"))}</span></label></fieldset>
        <div data-quick-kind="weight"><label class="quick-row" for="quick-kg"><span class="item-k">${esc(t("Weight"))} (${esc(unit)})</span><input class="item-chip" id="quick-kg" name="kg" inputmode="decimal" autocomplete="off" maxlength="7"></label></div>
        <div data-quick-kind="pressure" hidden>
          <label class="quick-row" for="quick-sys"><span class="item-k">${esc(t("Upper pressure (systolic)"))}</span><input class="item-chip" id="quick-sys" name="systolic" inputmode="numeric" autocomplete="off" maxlength="3"></label>
          <label class="quick-row" for="quick-dia"><span class="item-k">${esc(t("Lower pressure (diastolic)"))}</span><input class="item-chip" id="quick-dia" name="diastolic" inputmode="numeric" autocomplete="off" maxlength="3"></label>
          <label class="quick-row" for="quick-pulse"><span class="item-k">${esc(t("Pulse (optional)"))}</span><input class="item-chip" id="quick-pulse" name="pulse" inputmode="numeric" autocomplete="off" maxlength="3"></label></div>
        ${when()}`,
      (formEl) => {
        const { date, time } = dayAndTime(formEl);
        if (formEl.elements.quick_kind.value === "pressure") {
          const body = { date, time, systolic: num(formEl.elements.systolic.value), diastolic: num(formEl.elements.diastolic.value), pulse: formEl.elements.pulse.value.trim() ? num(formEl.elements.pulse.value) : null };
          if (!isNum(body.systolic) || !isNum(body.diastolic) || !formEl.elements.systolic.value.trim() || !formEl.elements.diastolic.value.trim()) throw new Error(t("Fill in both pressures."));
          return { send: () => post("manual/blood-pressure", body) };
        }
        const typed = num(formEl.elements.kg.value);
        if (!formEl.elements.kg.value.trim() || !isNum(typed) || typed <= 0) throw new Error(t("Fill in your weight."));
        return { send: () => post("manual/weight", { date, time, kg: Math.round(typed * kgPerWeightUnit() * 100) / 100 }) };
      },
      {
        sayOf: (saved) =>
          saved.kind === "weight"
            ? t("Saved: {value}.", { value: `${number(saved.kg / kgPerWeightUnit(), 1)} ${weightUnit()}` })
            : t("Saved: {value}.", { value: `${number(saved.systolic)}/${number(saved.diastolic)} mmHg` }),
      },
    );
    for (const radio of body.querySelectorAll('[name="quick_kind"]')) {
      radio.addEventListener("change", () => {
        for (const group of body.querySelectorAll("[data-quick-kind]")) group.hidden = group.dataset.quickKind !== radio.value;
      });
    }
  }

  async function activity() {
    const { SPORT_LABELS, sportName } = await import("./calendar_sport.js");
    const sports = Object.keys(SPORT_LABELS).filter((s) => s !== "multisport");
    const unit = distanceUnit();
    form(
      N("Activity"),
      `<label class="quick-row" for="quick-name"><span class="item-k">${esc(t("Title"))}</span><input class="item-chip" id="quick-name" name="name" maxlength="200" autocomplete="off"></label>
       <label class="quick-row" for="quick-sport"><span class="item-k">${esc(t("Sport"))}</span><select class="item-select" id="quick-sport" name="sport">${sports.map((s) => `<option value="${esc(s)}">${esc(sportName(s))}</option>`).join("")}</select></label>
       ${when()}
       <label class="quick-row" for="quick-min"><span class="item-k">${esc(t("Minutes"))}</span><input class="item-chip" id="quick-min" name="minutes" inputmode="numeric" autocomplete="off" maxlength="4" required></label>
       <label class="quick-row" for="quick-dist"><span class="item-k">${esc(t("Distance (optional)"))} (${esc(unit)})</span><input class="item-chip" id="quick-dist" name="distance" inputmode="decimal" autocomplete="off" maxlength="7"></label>`,
      (formEl) => {
        const { date, time } = dayAndTime(formEl);
        const minutes = num(formEl.elements.minutes.value);
        if (!isNum(minutes) || minutes <= 0) throw new Error(t("Fill in how many minutes."));
        const typed = formEl.elements.distance.value.trim();
        const distance = typed ? num(typed) : null;
        if (typed && (!isNum(distance) || distance < 0)) throw new Error(t("Give the distance as a number."));
        return {
          send: () =>
            post("manual/activity", {
              date,
              time,
              sport: formEl.elements.sport.value,
              name: formEl.elements.name.value.trim(),
              minutes,
              distance_km: distance === null ? null : Math.round(((distance * metresPerUnit()) / 1000) * 1000) / 1000,
            }),
        };
      },
      { sayOf: () => t("Saved: the activity is in your calendar.") },
    );
  }

  menu();
}
