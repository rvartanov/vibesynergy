// The small form "What you can use" under an answer of the AI coach (#256): what the athlete
// said ("no pool next week") filled in, with Save. It uses the same address as the row under
// Training → Gear, so the planned sessions follow in the same way, with one Undo. Everything
// from the message is set as text.
import { get, post } from "./api.js";
import { awayText, equipmentName, savedText } from "./equipment.js";
import { esc } from "./format.js";
import { t } from "./i18n.js";

/** What a change with a period takes the place of: overlapping periods, and "off for good". */
export function replaced({ off, away }, { items = [], from, to }) {
  if (!from) return { off: [], away: [] };
  return {
    off: off.filter((x) => items.includes(x)),
    away: away.filter((p) => items.includes(p.item) && p.from <= to && p.to >= from && !(p.from === from && p.to === to)),
  };
}

/** The stored choice with one change in it (`equipment_plan.with_change` does the same). */
export function applyChange({ off, away }, change) {
  const { items = [], from, to } = change;
  if (change.available) return { off: off.filter((x) => !items.includes(x)), away: away.filter((p) => !items.includes(p.item)) };
  if (!from) return { off: [...off, ...items.filter((x) => !off.includes(x))], away };
  const gone = replaced({ off, away }, change);
  const left = away.filter((p) => !gone.away.includes(p));
  const known = (item) => left.some((p) => p.item === item && p.from === from && p.to === to);
  return {
    off: off.filter((x) => !items.includes(x)),
    away: [...left, ...items.filter((x) => !known(x)).map((item) => ({ item, from, to }))],
  };
}

/** Whether the stored choice says this change already. */
export function isStored(data, change) {
  const next = applyChange(data, change);
  const said = ({ off, away }) => JSON.stringify([[...off].sort(), away.map((p) => `${p.item} ${p.from} ${p.to}`).sort()]);
  return said(next) === said(data) && (change.pool_m === undefined || change.pool_m === data.pool_m);
}

/** Whether a later form is about the same thing: the same items, and no two separate periods. */
export function supersedes(later, earlier) {
  const same = [...(later.items || [])].sort().join() === [...(earlier.items || [])].sort().join();
  if (!same || !later.from || !earlier.from) return same;
  return later.from <= earlier.to && later.to >= earlier.from;
}

let count = 0;

function replacedText(data, change) {
  const gone = replaced(data, change);
  const was = [...gone.away.map(awayText), ...gone.off.map((x) => t("{item}: until you tick it again", { item: equipmentName(x) }))];
  return was.length ? t("Takes the place of {what}.", { what: was.join("; ") }) : "";
}

function cardHtml(change, id, data) {
  const names = (change.items || []).map(equipmentName).join(", ");
  const line = (label, value) => `<p>${esc(label)}: <strong>${esc(value)}</strong></p>`;
  return `<h4 id="${id}">${esc(t("What you can use"))}</h4>
    <form novalidate aria-labelledby="${id}">
      ${names ? line(change.available ? t("Available again") : t("Not available"), names) : ""}
      ${change.pool_m ? line(t("Pool length"), t("{n} metres", { n: change.pool_m })) : ""}
      ${change.from ? `<div class="equipment-period">
        <label for="${id}-from">${esc(t("From"))}</label><input class="btn" type="date" id="${id}-from" value="${esc(change.from)}" data-from>
        <label for="${id}-to">${esc(t("Until and including"))}</label><input class="btn" type="date" id="${id}-to" value="${esc(change.to)}" data-to aria-describedby="${id}-error"></div>
        <p class="sub" role="alert" id="${id}-error" data-error></p>
        <p class="sub" role="status" data-replaced>${esc(replacedText(data, change))}</p>` : names && !change.available ? `<p class="sub">${esc(t("Until you tick it again."))}</p>` : ""}
      <p class="actions"><button class="btn primary" type="submit">${esc(t("Save"))}</button> <a class="btn" href="#/gear?open=available">${esc(t("Show all"))}</a></p>
    </form>
    <p class="sub fn-card-status" role="status" tabindex="-1" data-status></p>`;
}

// `form`: { change, message, index } of the answer it stands under; `data`: what is stored.
function draw(node, form, data, ui, message = "") {
  const { change } = form;
  node.innerHTML = cardHtml(change, ui.id, data);
  const find = (name) => node.querySelector(`[data-${name}]`);
  const save = node.querySelector("[type=submit]");
  const status = find("status");
  status.textContent = message;
  // Which stored period goes follows the dates as they are now.
  node.querySelectorAll("input").forEach((x) => x.addEventListener("change", () => {
    const [from, to] = [find("from").value, find("to").value];
    find("replaced").textContent = from && to ? replacedText(data, { ...change, from, to }) : "";
  }));
  node.querySelector("form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const asked = { ...change };
    if (change.from) {
      asked.from = find("from").value;
      asked.to = find("to").value;
      const error = !asked.from || !asked.to ? t("Give both dates.") : asked.to < asked.from ? t("The last day is before the first.") : asked.to < data.today ? t("This period is over.") : "";
      find("error").textContent = error;
      if (error) {
        find(asked.from ? "to" : "from").focus();
        return;
      }
    }
    save.disabled = true;
    status.textContent = t("Saving…");
    try {
      const { data: now } = await get("gear-available");
      const { data: done } = await post("gear-available", {
        ...applyChange(now, asked),
        seen_off: now.off,
        seen_away: now.away,
        ...(asked.pool_m ? { pool_m: asked.pool_m } : {}),
        chat: { message: form.message, index: form.index, ...(asked.from ? { from: asked.from, to: asked.to } : {}) },
      });
      closed(node, { ...form, change: asked }, { ...done, today: data.today }, ui, savedText(done), done.revision);
      ui.onDone(savedText(done));
    } catch (error) {
      save.disabled = false;
      status.textContent = t("Not saved: {error}", { error: error.message });
      save.focus();
    }
  });
}

// Saved, or over: the same card without Save; Undo while the plan change of this save is known.
function closed(node, form, data, ui, text, revision = null) {
  draw(node, form, data, ui, text);
  node.querySelectorAll("input").forEach((x) => { x.disabled = true; });
  node.querySelector("[type=submit]").remove();
  if (!revision) return;
  const status = node.querySelector("[data-status]");
  const undo = document.createElement("button");
  undo.type = "button";
  undo.className = "btn";
  undo.textContent = t("Undo");
  undo.addEventListener("click", async () => {
    undo.disabled = true;
    try {
      await post(`plan/revisions/${revision}/revert`, {});
      const { data: now } = await get("gear-available");
      // Changed once more since: the plan is back, what is stored stays.
      const stays = isStored(now, form.change);
      const said = stays ? t("Your plan is back, but what you can use was changed since and stays as it is.") : t("Undone.");
      if (stays) closed(node, form, now, ui, said);
      else draw(node, form, now, ui, said);
      node.querySelector("[data-status]").focus();
      ui.onDone(said);
    } catch (error) {
      undo.disabled = false;
      status.textContent = t("Not undone: {error}", { error: error.message });
    }
  });
  node.querySelector(".actions").prepend(undo, " ");
  status.focus();
}

/** Draws the forms in a chat log; an older one about the same says where the newer is. */
export async function hydrateEquipment(log, { onDone = () => {} } = {}) {
  const slots = [...log.querySelectorAll("[data-chat-equipment]")];
  const forms = slots.map((slot) => JSON.parse(slot.dataset.chatEquipment));
  let data = null;
  for (const [n, slot] of slots.entries()) {
    const form = forms[n];
    if (forms.slice(n + 1).some((later) => supersedes(later.change, form.change))) {
      if (slot.dataset.drawn !== "older") {
        slot.dataset.drawn = "older";
        slot.innerHTML = `<p class="sub">${esc(t("A newer form is shown further down."))}</p>`;
      }
      continue;
    }
    if (slot.dataset.drawn) continue;
    slot.dataset.drawn = "1";
    const node = document.createElement("section");
    node.className = "fn-card";
    const ui = { id: `chat-equipment-${++count}`, onDone };
    node.setAttribute("aria-labelledby", ui.id);
    try {
      data ??= (await get("gear-available")).data;
      if (form.change.to && form.change.to < data.today) closed(node, form, data, ui, t("This period is over."));
      else if (isStored(data, form.change)) closed(node, form, data, ui, t("Saved."));
      else draw(node, form, data, ui);
      slot.replaceChildren(node);
    } catch {
      slot.innerHTML = `<p class="sub">${esc(t("This part could not load right now."))}</p>`;
    }
  }
}
