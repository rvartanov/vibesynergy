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
  return `<label class="complaint-today"><span class="sub">${esc(t("Pain today"))}</span>
    <select class="btn" data-pain-today aria-label="${esc(`${titleOf(item)}: ${t("Pain today")}`)}"><option value="">–</option>${options}</select></label>`;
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

/** Bind the tiles in `host` (what injuryTilesHtml drew) to `injuries`. */
export function bindInjuryTiles(host, injuries, today, stale) {
  const byId = new Map(injuries.map((item) => [String(item.id), item]));
  const save = async (tile, send, focus) => {
    const item = byId.get(tile.dataset.injuryTile);
    let current = tile;
    let message = "";
    try {
      const reply = await send(item);
      if (stale() || !tile.isConnected) return;
      byId.set(String(item.id), reply.data);
      const fresh = document.createElement("template");
      fresh.innerHTML = tileHtml(reply.data, today);
      current = fresh.content.firstElementChild;
      tile.replaceWith(current);
      (current.querySelector(focus) || current.querySelector("[data-today]"))?.focus();
      message = t("Saved.");
    } catch (error) {
      message = t("Not saved: {error}", { error: error.message });
    }
    const status = current.querySelector("[data-injury-status]");
    if (status) status.textContent = message;
  };
  host.addEventListener("click", (event) => {
    const button = event.target.closest("[data-today]");
    if (!button) return;
    const kind = button.dataset.today;
    save(button.closest("[data-injury-tile]"), (item) => saveToday(item, kind), `[data-today="${kind}"]`);
  });
  host.addEventListener("change", (event) => {
    const select = event.target.closest("[data-pain-today]");
    if (!select || select.value === "") return;
    save(select.closest("[data-injury-tile]"), (item) => post("diary/injury", { injury_id: item.id, pain: Number(select.value) }), "[data-today]");
  });
}
