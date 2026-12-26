// What you can use (#256): the names of the items the workout method can ask for, and the
// row under Training → Gear. The row has the same ticks as the plan form, plus the periods an
// item is away. Nothing saves by itself: Save stores it all, and the planned sessions of the
// coming days follow, with one Undo for both.
import { get, post } from "./api.js";
import { dropUnsaved, inPlace, keepUnsaved, markDirty, offerRestore, storedUnsaved } from "./dirty_forms.js";
import { esc, longDate } from "./format.js";
import { N, t } from "./i18n.js";

const KEY = "gear-available";
const NAMES = {
  pool: N("Swimming pool"),
  pull_buoy: N("Pull buoy"), kickboard: N("Kickboard"), fins: N("Fins"), snorkel: N("Snorkel"), paddles: N("Paddles"),
  barbell: N("Barbell with a rack"), dumbbells: N("Dumbbells or kettlebells"), cable_machine: N("Cable machine"), pull_up_bar: N("Pull-up bar"),
  band: N("Resistance band"), foam_roller: N("Foam roller"),
  hills: N("A hill to run on"),
  power_meter: N("Power meter or smart trainer"),
};
export const equipmentName = (key) => (NAMES[key] ? t(NAMES[key]) : key.replaceAll("_", " "));

const GROUPS = [["swim", N("Swimming")], ["run", N("Running")], ["ride", N("Cycling")], ["strength", N("Strength")], ["light", N("Mobility and core")]];

export const availableSummary = (off, away) => [
  off.length ? t("{n} not available", { n: off.length }) : "",
  away.length ? t("{n} away for a while", { n: away.length }) : "",
].filter(Boolean).join(" · ") || t("Everything");

export const awayText = (p) => t("{item}: {from} to {to}", { item: equipmentName(p.item), from: longDate(p.from), to: longDate(p.to) });

function awayHtml(away) {
  if (!away.length) return `<p class="sub">${esc(t("Nothing is away."))}</p>`;
  return `<ul class="plain-services">${away.map((p, i) => `<li><span>${esc(awayText(p))}</span>
    <button class="btn small" type="button" data-away-remove="${i}" aria-label="${esc(t("Remove {what}", { what: awayText(p) }))}">${esc(t("Remove"))}</button></li>`).join("")}</ul>`;
}

/** What the plan did after Save, in one or two sentences. */
export function savedText({ changed, dropped, back, by_hand: byHand, waits, error }) {
  if (error) return t("Saved, but your plan could not follow. Try again later.");
  if (waits) return t("Saved. Your sessions follow when the plan change that is running is done.");
  return [
    t("Saved."),
    changed === 1 ? t("1 session in the coming 14 days adapted.") : changed ? t("{n} sessions in the coming 14 days adapted.", { n: changed }) : "",
    dropped === 1 ? t("1 swim left out.") : dropped ? t("{n} swims left out.", { n: dropped }) : "",
    back === 1 ? t("1 swim is back in your plan.") : back ? t("{n} swims are back in your plan.", { n: back }) : "",
    byHand === 1 ? t("1 customised session still uses something you do not have; ask your AI coach to change it.") : byHand ? t("{n} customised sessions still use something you do not have; ask your AI coach to change them.", { n: byHand }) : "",
  ].filter(Boolean).join(" ");
}

// The usual pools; any other length is typed.
const POOLS = [25, 50];
function poolHtml(length) {
  const usual = POOLS.includes(length);
  return `<div class="pool-length"><label for="pool-length">${esc(t("Pool length"))}</label>
    <select class="btn" id="pool-length" data-pool-length aria-describedby="pool-hint">${POOLS.map((m) => `<option value="${m}"${m === length ? " selected" : ""}>${esc(t("{n} metres", { n: m }))}</option>`).join("")}<option value=""${usual ? "" : " selected"}>${esc(t("Another length"))}</option></select>
    <span data-pool-other${usual ? " hidden" : ""}><label for="pool-other">${esc(t("Length in metres"))}</label>
      <input class="btn" id="pool-other" type="number" inputmode="decimal" min="10" max="100" step="0.01" data-pool-typed value="${usual ? "" : esc(String(length))}" aria-describedby="pool-error"></span>
    <p class="sub" id="pool-hint">${esc(t("Distances come out on whole lengths, also on your watch."))}</p>
    <p class="sub" role="alert" id="pool-error" data-pool-error></p></div>`;
}

function formHtml(data) {
  const off = new Set(data.off);
  const items = GROUPS.flatMap(([group]) => data.groups[group] || []);
  const ticks = GROUPS.filter(([group]) => data.groups[group]?.length).map(([group, title]) => `<fieldset class="settings-field equipment-ticks"><legend>${esc(t(title))}</legend>
    ${data.groups[group].map((key) => `<label class="check"><input type="checkbox" name="available" value="${esc(key)}"${off.has(key) ? "" : " checked"}> <span>${esc(equipmentName(key))}</span></label>${key === "pool" ? poolHtml(data.pool_m) : ""}`).join("")}</fieldset>`).join("");
  return `<form novalidate data-available-form data-dirty-key="${KEY}" aria-label="${esc(t("What you can use"))}">
    <p class="sub">${esc(t("Untick what you do not have. Your workouts then go without it."))}</p>
    ${ticks}
    <fieldset class="settings-field"><legend>${esc(t("Away for a while"))}</legend>
      <div data-away-list>${awayHtml(data.away)}</div>
      <button class="btn" type="button" data-away-open aria-expanded="false" aria-controls="away-add">${esc(t("Add a period"))}</button>
      <div class="gear-service-add" id="away-add" hidden>
        <label for="away-item">${esc(t("What"))}</label>
        <select class="btn" id="away-item" data-away-item>${items.map((key) => `<option value="${esc(key)}">${esc(equipmentName(key))}</option>`).join("")}</select>
        <label for="away-from">${esc(t("From"))}</label><input class="btn" id="away-from" type="date" data-away-from>
        <label for="away-to">${esc(t("Until and including"))}</label><input class="btn" id="away-to" type="date" data-away-to aria-describedby="away-error">
        <p class="sub" role="alert" id="away-error" data-away-error></p>
        <button class="btn" type="button" data-away-add>${esc(t("Add"))}</button>
      </div></fieldset>
    <p class="actions"><button class="btn primary" type="submit">${esc(t("Save"))}</button></p>
    <p class="sub" role="status" aria-live="polite" data-available-status></p>
  </form>`;
}

/** The closed row on the Gear page; `data` from `gear-available`. */
export function availableHtml(data) {
  if (!data || !GROUPS.some(([group]) => data.groups[group]?.length)) return "";
  return `<details class="collapsible card" name="gear-cards" data-available><summary>${esc(t("What you can use"))} <span class="sub" data-available-summary>${esc(availableSummary(data.off, data.away))}</span></summary>
    <div data-available-body>${formHtml(data)}</div></details>`;
}

export function bindAvailable(view, data) {
  const key = inPlace(view, KEY);
  const card = view.querySelector("[data-available]");
  if (!card) return;
  const form = card.querySelector("[data-available-form]");
  const find = (name) => form.querySelector(`[data-${name}]`);
  const status = find("available-status");
  const add = form.querySelector('[id$="away-add"]');
  const opener = find("away-open");
  let away = [...data.away];
  let seen = { off: data.off, away: data.away }; // what this form last read
  let pool = data.pool_m; // the length this form last read
  const length = find("pool-length");
  length?.addEventListener("change", () => {
    find("pool-other").hidden = Boolean(length.value);
    find("pool-error").textContent = "";
    if (!length.value) find("pool-typed").focus();
  });
  const drawPool = () => {
    if (!length) return;
    const usual = POOLS.includes(pool);
    length.value = usual ? String(pool) : "";
    find("pool-typed").value = usual ? "" : String(pool);
    find("pool-other").hidden = usual;
  };
  find("pool-typed")?.addEventListener("input", () => { find("pool-error").textContent = ""; });
  // The chosen length, or null when it does not fit.
  const chosenPool = () => {
    if (!length) return pool;
    const metres = Number(length.value || find("pool-typed").value);
    const fits = metres >= 10 && metres <= 100;
    find("pool-error").textContent = fits ? "" : t("Pool length: {low} to {high} metres.", { low: 10, high: 100 });
    return fits ? Math.round(metres * 100) / 100 : null;
  };
  const drawAway = () => { find("away-list").innerHTML = awayHtml(away); };
  // What is not saved yet stays in this tab, with what it was read from: Save then changes
  // only what you changed.
  const keep = () => {
    markDirty(key);
    keepUnsaved(key, {
      off: [...form.querySelectorAll('[name="available"]:not(:checked)')].map((box) => box.value),
      away, seen, pool,
      length: length?.value, typed: find("pool-typed")?.value,
      period: add.hidden ? null : ["item", "from", "to"].map((name) => find(`away-${name}`).value),
    });
  };
  form.addEventListener("input", keep);
  form.addEventListener("change", keep);
  const show = (open) => { add.hidden = !open; opener.setAttribute("aria-expanded", String(open)); };

  opener.addEventListener("click", () => {
    show(add.hidden);
    if (!add.hidden) find("away-item").focus();
  });
  // Takes the filled-in period into the list; false when it does not fit.
  const take = () => {
    const period = { item: find("away-item").value, from: find("away-from").value, to: find("away-to").value };
    const error = !period.from || !period.to ? t("Give both dates.") : period.to < period.from ? t("The last day is before the first.") : "";
    find("away-error").textContent = error;
    if (error) return false;
    away = [...away, period].sort((a, b) => a.from.localeCompare(b.from));
    find("away-from").value = "";
    find("away-to").value = "";
    drawAway();
    show(false);
    keep();
    return true;
  };
  find("away-add").addEventListener("click", () => {
    if (take()) opener.focus();
    else find(find("away-from").value ? "away-to" : "away-from").focus();
  });
  find("away-list").addEventListener("click", (event) => {
    const button = event.target.closest("[data-away-remove]");
    if (!button) return;
    away = away.filter((_, i) => i !== Number(button.dataset.awayRemove));
    keep();
    drawAway();
    opener.focus();
  });

  const undoButton = (revision) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "btn small";
    button.textContent = t("Undo");
    button.addEventListener("click", async () => {
      button.disabled = true;
      try {
        await post(`plan/revisions/${revision}/revert`, {});
        const fresh = (await get("gear-available")).data;
        if (!card.isConnected) return;
        const body = card.querySelector("[data-available-body]");
        body.innerHTML = formHtml(fresh);
        card.querySelector("[data-available-summary]").textContent = availableSummary(fresh.off, fresh.away);
        dropUnsaved(key);
        bindAvailable(view, fresh);
        const line = body.querySelector("[data-available-status]");
        line.textContent = t("Undone.");
        body.querySelector("[type=submit]").focus();
      } catch (error) {
        button.disabled = false;
        status.firstChild.textContent = `${t("Not undone: {error}", { error: error.message })} `;
      }
    });
    return button;
  };

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    // A period that was filled in but not added yet counts too.
    if (!add.hidden && (find("away-from").value || find("away-to").value) && !take()) {
      find("away-to").focus();
      return;
    }
    const metres = chosenPool();
    if (metres === null) {
      find("pool-typed").focus();
      return;
    }
    const save = form.querySelector("[type=submit]");
    // What is switched off but has no tick here (the method does not list it now) stays off.
    const boxes = [...form.querySelectorAll('[name="available"]')];
    const off = [...seen.off.filter((key) => !boxes.some((box) => box.value === key)), ...boxes.filter((box) => !box.checked).map((box) => box.value)];
    const hold = (on) => [save, ...form.querySelectorAll("fieldset")].forEach((x) => { x.disabled = on; });
    hold(true); // an edit made meanwhile would be drawn over
    status.textContent = t("Saving…");
    try {
      const { data: done } = await post("gear-available", { off, away, seen_off: seen.off, seen_away: seen.away, ...(metres === pool ? {} : { pool_m: metres }) });
      // Also what someone else changed while the form was open.
      seen = { off: done.off, away: done.away };
      away = [...done.away];
      pool = done.pool_m;
      drawPool();
      drawAway();
      boxes.forEach((box) => { box.checked = !done.off.includes(box.value); });
      dropUnsaved(key);
      card.querySelector("[data-available-summary]").textContent = availableSummary(done.off, done.away);
      status.textContent = `${savedText(done)} `;
      if (done.revision) status.append(undoButton(done.revision));
    } catch (error) {
      status.textContent = t("Not saved: {error}", { error: error.message });
    }
    hold(false);
  });

  const kept = storedUnsaved(key);
  if (!kept) return;
  offerRestore(card.parentElement, key, {
    before: card,
    onRestore: () => {
      card.open = true;
      ({ away, seen, pool } = kept);
      for (const box of form.querySelectorAll('[name="available"]')) box.checked = !kept.off.includes(box.value);
      drawAway();
      if (length) {
        length.value = kept.length;
        find("pool-typed").value = kept.typed;
        find("pool-other").hidden = Boolean(kept.length);
      }
      show(Boolean(kept.period));
      ["item", "from", "to"].forEach((name, i) => { if (kept.period) find(`away-${name}`).value = kept.period[i]; });
      markDirty(key);
      form.querySelector("input, select").focus();
    },
  });
}
