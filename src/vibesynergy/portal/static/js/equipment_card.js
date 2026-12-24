// The small form "What you can use" under an answer of the AI coach (#256): what the athlete
// said ("no pool next week") filled in, with Save. It uses the same address as the row under
// Training → Gear, so the planned sessions follow in the same way, with one Undo. Everything
// from the message is set as text.
import { get, post } from "./api.js";
import { equipmentName, savedText } from "./equipment.js";
import { esc } from "./format.js";
import { t } from "./i18n.js";

/** The stored choice with one change in it (`equipment_plan.with_change` does the same). */
export function applyChange({ off, away }, change) {
  const { items = [], from, to } = change;
  if (change.available) return { off: off.filter((x) => !items.includes(x)), away: away.filter((p) => !items.includes(p.item)) };
  if (!from) return { off: [...off, ...items.filter((x) => !off.includes(x))], away };
  const known = (item) => away.some((p) => p.item === item && p.from === from && p.to === to);
  return { off, away: [...away, ...items.filter((x) => !known(x)).map((item) => ({ item, from, to }))] };
}

/** Whether the stored choice says this change already. */
export function isStored(data, change) {
  const next = applyChange(data, change);
  return next.off.length === data.off.length && next.away.length === data.away.length
    && (change.pool_m === undefined || change.pool_m === data.pool_m);
}

let count = 0;

function cardHtml(change, id) {
  const names = (change.items || []).map(equipmentName).join(", ");
  const line = (label, value) => `<p>${esc(label)}: <strong>${esc(value)}</strong></p>`;
  return `<h4 id="${id}">${esc(t("What you can use"))}</h4>
    <form novalidate aria-labelledby="${id}">
      ${names ? line(change.available ? t("Available again") : t("Not available"), names) : ""}
      ${change.pool_m ? line(t("Pool length"), t("{n} metres", { n: change.pool_m })) : ""}
      ${change.from ? `<div class="equipment-period">
        <label for="${id}-from">${esc(t("From"))}</label><input class="btn" type="date" id="${id}-from" value="${esc(change.from)}" data-from>
        <label for="${id}-to">${esc(t("Until and including"))}</label><input class="btn" type="date" id="${id}-to" value="${esc(change.to)}" data-to aria-describedby="${id}-error"></div>
        <p class="sub" role="alert" id="${id}-error" data-error></p>` : names && !change.available ? `<p class="sub">${esc(t("Until you tick it again."))}</p>` : ""}
      <p class="actions"><button class="btn primary" type="submit">${esc(t("Save"))}</button> <a class="btn" href="#/gear?open=available">${esc(t("Show all"))}</a></p>
    </form>
    <p class="sub fn-card-status" role="status" tabindex="-1" data-status></p>`;
}

function draw(node, change, onDone, id, message = "") {
  node.innerHTML = cardHtml(change, id);
  const find = (name) => node.querySelector(`[data-${name}]`);
  const form = node.querySelector("form");
  const save = form.querySelector("[type=submit]");
  const status = find("status");
  status.textContent = message;
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const asked = { ...change };
    if (change.from) {
      asked.from = find("from").value;
      asked.to = find("to").value;
      const error = !asked.from || !asked.to ? t("Give both dates.") : asked.to < asked.from ? t("The last day is before the first.") : "";
      find("error").textContent = error;
      if (error) {
        find(asked.from ? "to" : "from").focus();
        return;
      }
    }
    save.disabled = true;
    status.textContent = t("Saving…");
    try {
      const { data } = await get("gear-available");
      const { data: done } = await post("gear-available", {
        ...applyChange(data, asked),
        seen_off: data.off,
        seen_away: data.away,
        ...(asked.pool_m ? { pool_m: asked.pool_m } : {}),
      });
      saved(node, asked, onDone, id, savedText(done), done.revision);
      onDone(savedText(done));
    } catch (error) {
      save.disabled = false;
      status.textContent = t("Not saved: {error}", { error: error.message });
      save.focus();
    }
  });
}

// Saved: the same card without its fields; Undo while the plan change of this save is known.
function saved(node, change, onDone, id, text, revision = null) {
  draw(node, change, onDone, id, text);
  node.querySelectorAll("input").forEach((x) => { x.disabled = true; });
  node.querySelector("[type=submit]").remove();
  const status = node.querySelector("[data-status]");
  if (revision) {
    const undo = document.createElement("button");
    undo.type = "button";
    undo.className = "btn";
    undo.textContent = t("Undo");
    undo.addEventListener("click", async () => {
      undo.disabled = true;
      try {
        await post(`plan/revisions/${revision}/revert`, {});
        draw(node, change, onDone, id, t("Undone."));
        node.querySelector("[data-status]").focus();
        onDone(t("Undone."));
      } catch (error) {
        undo.disabled = false;
        status.textContent = t("Not undone: {error}", { error: error.message });
      }
    });
    node.querySelector(".actions").prepend(undo, " ");
    status.focus();
  }
}

/** Draws the forms in a chat log; an older one with the same items says where the newer is. */
export async function hydrateEquipment(log, { onDone = () => {} } = {}) {
  const slots = [...log.querySelectorAll("[data-chat-equipment]")];
  const about = (slot) => (JSON.parse(slot.dataset.chatEquipment).items || []).join();
  const newest = new Map(slots.map((slot) => [about(slot), slot]));
  let data = null;
  for (const slot of slots) {
    if (newest.get(about(slot)) !== slot) {
      if (slot.dataset.drawn !== "older") {
        slot.dataset.drawn = "older";
        slot.innerHTML = `<p class="sub">${esc(t("A newer form is shown further down."))}</p>`;
      }
      continue;
    }
    if (slot.dataset.drawn) continue;
    slot.dataset.drawn = "1";
    const change = JSON.parse(slot.dataset.chatEquipment);
    const node = document.createElement("section");
    node.className = "fn-card";
    const id = `chat-equipment-${++count}`;
    node.setAttribute("aria-labelledby", id);
    try {
      data ??= (await get("gear-available")).data;
      if (isStored(data, change)) saved(node, change, onDone, id, t("Saved."));
      else draw(node, change, onDone, id);
      slot.replaceChildren(node);
    } catch {
      slot.innerHTML = `<p class="sub">${esc(t("This part could not load right now."))}</p>`;
    }
  }
}
