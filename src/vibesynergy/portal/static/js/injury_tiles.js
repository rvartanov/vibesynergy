// Today: one tile per open complaint next to the check-in (#911), to rate it every day in the
// same place. It shows the same status as Health → Complaints and saves through the same
// injury log (complaint_parts.js). A saved answer redraws its own tile only, so words typed in
// the check-in's say-it box stay.
import { post } from "./api.js";
import { isIllness, kindIcon, saveToday, titleOf, todayButtonsHtml, trendHtml } from "./complaint_parts.js";
import { esc, isNum, number } from "./format.js";
import { t } from "./i18n.js";

const entryOf = (item, today) => (item.pain_log || []).find((entry) => entry.date === today);
const openOnly = (injuries) => injuries.filter((item) => item.status !== "resolved");

/** Whether every open complaint has an entry for today: nothing left to ask. */
export function allRated(injuries, today) {
  return openOnly(injuries).every((item) => entryOf(item, today));
}

// Without any score yet there is none to carry on, so the first answer is the score itself.
function askHtml(item, today) {
  if (isIllness(item) || isNum(item.latest_pain)) {
    return todayButtonsHtml({ chosen: entryOf(item, today)?.course ?? null, name: titleOf(item) });
  }
  return painFormHtml(item);
}

/** The score as a choice with its own Save. `current` is chosen to start with. */
function painFormHtml(item, { current = null, id = "" } = {}) {
  const options = Array.from({ length: 11 }, (_, n) => `<option value="${n}"${n === current ? " selected" : ""}>${esc(number(n))}</option>`).join("");
  return `<form class="complaint-today" data-pain-today${id ? ` id="${id}" hidden` : ""}><label class="sub">${esc(t("Pain today"))}
    <select class="btn" name="pain" required aria-label="${esc(`${titleOf(item)}: ${t("Pain today")}`)}">${isNum(current) ? "" : `<option value="">–</option>`}${options}</select></label>
    <button class="btn" type="submit">${esc(t("Save"))}</button></form>`;
}

// Under the rating (#959): change the score, and close the complaint.
function actionsHtml(item, id) {
  const scored = !isIllness(item) && isNum(item.latest_pain);
  const button = (attrs, text) => `<button class="btn small" type="button" ${attrs} aria-label="${esc(`${titleOf(item)}: ${text}`)}">${esc(text)}</button>`;
  return `<div class="complaint-today">
      ${scored ? button(`data-pain-open aria-expanded="false" aria-controls="${id}-pain"`, t("Change pain score")) : ""}
      ${button("data-resolve", t("Resolved"))}
    </div>
    ${scored ? painFormHtml(item, { current: item.latest_pain, id: `${id}-pain` }) : ""}`;
}

function tileHtml(item, today) {
  const line = item.status_line || {};
  const id = `dash-injury-${String(item.id).replace(/[^a-zA-Z0-9_-]/g, "-")}`;
  // Just closed here: one line with Undo, until the page is drawn again.
  if (item.status === "resolved") {
    return `<section class="card dash-injury" data-injury-tile="${esc(item.id)}" aria-labelledby="${id}">
    <div class="complaint-main">${kindIcon(item)}<div class="complaint-what"><h2 id="${id}">${esc(t("{title}: resolved", { title: titleOf(item) }))}</h2></div>
      <button class="btn small" type="button" data-reopen>${esc(t("Undo"))}</button></div>
    <p class="sub" role="status" data-injury-status></p>
  </section>`;
  }
  const score = !isIllness(item) && isNum(item.latest_pain) ? `<span class="complaint-score">${esc(t("{n}/10", { n: number(item.latest_pain) }))}</span>` : "";
  return `<section class="card dash-injury" data-injury-tile="${esc(item.id)}" aria-labelledby="${id}">
    <div class="complaint-main">${kindIcon(item)}<div class="complaint-what">
      <div class="complaint-line"><h2 id="${id}"><a href="#/injuries">${esc(titleOf(item))}</a></h2>${score}${trendHtml(line.trend)}</div>
      ${line.training ? `<p class="sub complaint-training">${esc(line.training)}</p>` : ""}
    </div></div>
    ${askHtml(item, today)}
    ${actionsHtml(item, id)}
    <p class="sub" role="status" data-injury-status></p>
  </section>`;
}

export function injuryTilesHtml(injuries, today) {
  return `<div class="dash-block-group" data-injury-tiles>${openOnly(injuries).map((item) => tileHtml(item, today)).join("")}</div>`;
}

// The complaint each tile on the page shows, and the last save of each complaint.
const items = new WeakMap();
const saves = new Map();
const before = new Map(); // what a complaint was before it was closed here, for Undo

const tileOf = (id) => document.querySelector(`[data-injury-tile="${CSS.escape(id)}"]`);

// `focus` finds the control in the new tile that takes over the focus.
// Answers on one tile are saved one after the other, so none is lost and the tile shows what the
// log holds. A score being chosen stays while another answer is saved; `scored` is its own Save.
function save(tile, send, today, stale, options = {}) {
  const id = tile.dataset.injuryTile;
  const item = items.get(tile);
  // What the log said last in this row of saves: the next one builds on it, also when the tile
  // has left the page.
  const row = saves.get(id) || { done: Promise.resolve(), waiting: 0, item };
  saves.set(id, row);
  row.waiting += 1;
  row.done = row.done.then(async () => {
    await saveNow(id, row, send, today, stale, options);
    row.waiting -= 1;
    if (!row.waiting) saves.delete(id);
  });
}

/** Move a score being chosen from the old tile to the new one; the form, or null. The score
 * just saved (`scored`) is no longer being chosen. */
function keepForm(old, fresh, scored = null) {
  const form = old.querySelector("[data-pain-today]:not([hidden])");
  if (form && scored !== null && form.elements.pain.value === String(scored)) return null;
  const slot = fresh.querySelector("[data-pain-today]");
  if (!form || slot?.id !== form.id) return null;
  slot.replaceWith(form);
  fresh.querySelector("[data-pain-open]")?.setAttribute("aria-expanded", "true");
  return form;
}

/** Draw the tiles again for `injuries` (the say-it box logged something). A complaint closed
 * here keeps its line with Undo, and a score being chosen stays. */
export function redrawInjuryTiles(host, injuries, today, stale) {
  const template = document.createElement("template");
  template.innerHTML = injuryTilesHtml(injuries, today);
  const fresh = template.content.firstElementChild;
  const active = document.activeElement;
  const old = [...host.querySelectorAll("[data-injury-tile]")];
  host.replaceWith(fresh);
  bindInjuryTiles(fresh, injuries, today, stale);
  for (const tile of old) {
    const id = tile.dataset.injuryTile;
    const now = tileOf(id);
    // The list may be older than an answer on the tile: a closed tile and one being saved stay.
    if (saves.has(id) || items.get(tile)?.status === "resolved") {
      if (now) now.replaceWith(tile);
      else fresh.append(tile);
    } else if (now) keepForm(tile, now);
  }
  if (active !== document.activeElement && fresh.contains(active)) active.focus();
}

async function saveNow(id, row, send, today, stale, { focus = "[data-today]", scored = null }) {
  let message = "";
  try {
    const reply = await send(row.item);
    row.item = reply.data;
    // The tiles may have been drawn again meanwhile: update the one on the page now.
    const old = tileOf(id);
    if (stale() || !old) return;
    const template = document.createElement("template");
    template.innerHTML = tileHtml(reply.data, today);
    const fresh = template.content.firstElementChild;
    items.set(fresh, reply.data);
    // Focus stays on the answer, unless the athlete has moved on to something else.
    const active = old.contains(document.activeElement) ? document.activeElement : null;
    old.replaceWith(fresh);
    const form = keepForm(old, fresh, scored);
    if (form && active && form.contains(active)) active.focus();
    else if (active) (fresh.querySelector(focus) || fresh.querySelector("[data-today]"))?.focus();
    message = t("Saved.");
  } catch (error) {
    message = t("Not saved: {error}", { error: error.message });
  }
  if (!stale()) sayOnTile(id, message);
}

/** Say `message` on the tile of complaint `id`, when it is on the page. */
export function sayOnTile(id, message) {
  const status = tileOf(id)?.querySelector("[data-injury-status]");
  if (status) status.textContent = message;
}

/** Bind the tiles in `host` (what injuryTilesHtml drew) to `injuries`. */
export function bindInjuryTiles(host, injuries, today, stale) {
  const byId = new Map(injuries.map((item) => [String(item.id), item]));
  for (const tile of host.querySelectorAll("[data-injury-tile]")) items.set(tile, byId.get(tile.dataset.injuryTile));
  host.addEventListener("click", (event) => {
    const button = event.target.closest("button");
    const tile = button?.closest("[data-injury-tile]");
    if (!tile) return;
    if ("today" in button.dataset) {
      const kind = button.dataset.today;
      save(tile, (item) => saveToday(item, kind), today, stale, { focus: `[data-today="${kind}"]` });
    } else if ("painOpen" in button.dataset) {
      const form = tile.querySelector("[data-pain-today]");
      form.hidden = !form.hidden;
      button.setAttribute("aria-expanded", String(!form.hidden));
      if (!form.hidden) form.elements.pain.focus();
    } else if ("resolve" in button.dataset) {
      save(tile, async (item) => {
        if (item.status === "resolved") return { data: item }; // a second tap
        const reply = await post("diary/injury", { injury_id: item.id, status: "resolved" });
        before.set(String(item.id), { status: item.status, ...(reply.data.sick_until ? { sick_until: reply.data.sick_until } : {}) });
        return reply;
      }, today, stale, { focus: "[data-reopen]" });
    } else if ("reopen" in button.dataset) {
      save(tile, (item) => post("diary/injury", { injury_id: item.id, status: "active", ...before.get(String(item.id)) }), today, stale, { focus: "[data-resolve]" });
    }
  });
  host.addEventListener("submit", (event) => {
    event.preventDefault();
    const pain = Number(new FormData(event.target).get("pain"));
    save(event.target.closest("[data-injury-tile]"), (item) => post("diary/injury", { injury_id: item.id, pain, score_only: true }), today, stale, { focus: "[data-pain-open]", scored: pain });
  });
}
