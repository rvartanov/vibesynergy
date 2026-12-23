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
  const options = Array.from({ length: 11 }, (_, n) => `<option value="${n}">${esc(number(n))}</option>`).join("");
  return `<form class="complaint-today" data-pain-today><label class="sub">${esc(t("Pain today"))}
    <select class="btn" name="pain" required aria-label="${esc(`${titleOf(item)}: ${t("Pain today")}`)}"><option value="">–</option>${options}</select></label>
    <button class="btn" type="submit">${esc(t("Save"))}</button></form>`;
}

function tileHtml(item, today) {
  const line = item.status_line || {};
  const id = `dash-injury-${String(item.id).replace(/[^a-zA-Z0-9_-]/g, "-")}`;
  const score = !isIllness(item) && isNum(item.latest_pain) ? `<span class="complaint-score">${esc(t("{n}/10", { n: number(item.latest_pain) }))}</span>` : "";
  return `<section class="card dash-injury" data-injury-tile="${esc(item.id)}" aria-labelledby="${id}">
    <div class="complaint-main">${kindIcon(item)}<div class="complaint-what">
      <div class="complaint-line"><h2 id="${id}"><a href="#/injuries">${esc(titleOf(item))}</a></h2>${score}${trendHtml(line.trend)}</div>
      ${line.training ? `<p class="sub complaint-training">${esc(line.training)}</p>` : ""}
    </div></div>
    ${askHtml(item, today)}
    <p class="sub" role="status" data-injury-status></p>
  </section>`;
}

export function injuryTilesHtml(injuries, today) {
  return `<div class="dash-block-group" data-injury-tiles>${openOnly(injuries).map((item) => tileHtml(item, today)).join("")}</div>`;
}

// The complaint each tile on the page shows, and the ones being saved.
const items = new WeakMap();
const saving = new Set();

const tileOf = (id) => document.querySelector(`[data-injury-tile="${CSS.escape(id)}"]`);

async function save(tile, send, today, stale) {
  const id = tile.dataset.injuryTile;
  if (saving.has(id)) return; // one answer at a time, so the tile shows what the log holds
  saving.add(id);
  let message = "";
  try {
    const reply = await send(items.get(tile));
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
    if (active) (fresh.querySelector(`[data-today="${active.dataset.today}"]`) || fresh.querySelector("[data-today]"))?.focus();
    message = t("Saved.");
  } catch (error) {
    message = t("Not saved: {error}", { error: error.message });
  } finally {
    saving.delete(id);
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
    const button = event.target.closest("[data-today]");
    if (button) save(button.closest("[data-injury-tile]"), (item) => saveToday(item, button.dataset.today), today, stale);
  });
  host.addEventListener("submit", (event) => {
    event.preventDefault();
    const pain = Number(new FormData(event.target).get("pain"));
    save(event.target.closest("[data-injury-tile]"), (item) => post("diary/injury", { injury_id: item.id, pain }), today, stale);
  });
}
