// What was skipped in the plan (#330): a skipped session shows with Put back in Plan →
// Calendar; it returns exactly as it was before the skip, or a line says why it cannot. A
// planned session is moved or skipped in the item sheet (plan_item.js, #424 phase d2).
import { post } from "./api.js";
import { esc, hoursMinutes, isNum, number } from "./format.js";
import { N, t } from "./i18n.js";
import { revisionHref } from "./revision_status.js";
import { sportIcon, sportKey } from "./symbols.js";

// Why a skipped session cannot be put back (plan_model.PUT_BACK_WHY), one line each.
const PUT_BACK_WHY = {
  past: N("The day is past: a session on a past day cannot be put back."),
  changed: N("The session changed after the skip, so it cannot be put back as it was."),
  revision: N("A plan change took this session out."),
  replaced: N("Another session took its place on that day after the skip."),
};

/**
 * One skipped session (`schedule` day `skipped`): its title, a Skipped mark, time and
 * distance, and Put back, or why it cannot be put back. A list item of the calendar's day.
 */
export function skippedHtml(item, { editable = true } = {}) {
  const facts = [isNum(item.duration_s) && item.duration_s > 0 ? hoursMinutes(item.duration_s) : "", isNum(item.distance_m) && item.distance_m > 0 ? `${number(item.distance_m / 1000, 1)} km` : ""].filter(Boolean).join(" · ");
  const why = item.put_back?.why;
  const revision = item.put_back?.revision;
  const revisionNote = revision ? `<p class="sub">${esc(t(PUT_BACK_WHY.revision))} <a href="${esc(revisionHref(revision.id))}">${esc(t("See that change"))}</a></p>` : "";
  const action = !editable ? ""
    : revision ? revisionNote
    : item.put_back?.available
      ? `<div class="filters"><button class="btn" type="button" data-put-back="${esc(item.session_id)}">${esc(t("Put back"))}</button></div><p class="sub" role="status" data-edit-status></p>`
      : why ? `<p class="sub">${esc(t(PUT_BACK_WHY[why] || PUT_BACK_WHY.changed))}</p>` : "";
  return `<li class="sched-entry is-skipped" data-sport="${esc(sportKey(item.sport))}" data-put-back-box><span class="sport-icon">${sportIcon(sportKey(item.sport))}</span>
    <div><b>${esc(item.title || "")}</b> <span class="chip">${esc(t("Skipped"))}</span>${facts ? `<div class="sub">${esc(facts)}</div>` : ""}${action}</div></li>`;
}

/**
 * Wire the Put back buttons inside `root` (once). `putBack()` runs after a session was put
 * back (to draw the page again); its status line says so first.
 */
export function bindSessionEdits(root, { skipped = () => {}, putBack = skipped } = {}) {
  root.addEventListener("click", async (event) => {
    const back = event.target.closest("[data-put-back]");
    if (!back || !root.contains(back)) return;
    const line = back.closest("[data-put-back-box]")?.querySelector("[data-edit-status]");
    back.disabled = true;
    try {
      await post("plan/session/put-back", { session_id: back.dataset.putBack });
      if (line) line.textContent = t("Put back. The calendar, intervals.icu and Garmin show it within minutes.");
      await putBack(back.dataset.putBack);
    } catch (error) {
      if (line) line.textContent = t("Not saved: {error}", { error: t(error.message) });
    } finally {
      if (back.isConnected) back.disabled = false;
    }
  });
}
