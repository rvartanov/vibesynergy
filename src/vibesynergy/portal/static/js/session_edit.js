// Move or skip a planned session while VibeSynergy leads the plan (#247): one control, on
// Plan → Week's coming days and on the day you pick in Plan → Calendar. "Change" folds
// open to a date and Move, or Skip this session (asked first). The plan, intervals.icu and
// Garmin follow within minutes. A skipped session shows with Put back (#330): it returns
// exactly as it was before the skip, or a line says why it cannot.
import { summarySpan } from "./accordion.js";
import { post } from "./api.js";
import { esc, hoursMinutes, isNum, number } from "./format.js";
import { N, t } from "./i18n.js";
import { sportIcon, sportKey } from "./symbols.js";

// Why a skipped session cannot be put back (plan_model.PUT_BACK_WHY), one line each.
const PUT_BACK_WHY = {
  past: N("The day is past: a session on a past day cannot be put back."),
  changed: N("The session changed after the skip, so it cannot be put back as it was."),
  revision: N("A plan revision took this session out: undo that revision instead."),
  replaced: N("Another session took its place on that day after the skip."),
};

/**
 * One skipped session (`schedule` day `skipped`, Plan → Week `upcoming.skipped`): its title,
 * a Skipped mark, time and distance, and Put back, or why it cannot be put back. `tag` is
 * the element it is drawn as (an `li` in a list, a `div` elsewhere).
 */
export function skippedHtml(item, { editable = true, tag = "li", cls = "sched-entry" } = {}) {
  const facts = [isNum(item.duration_s) && item.duration_s > 0 ? hoursMinutes(item.duration_s) : "", isNum(item.distance_m) && item.distance_m > 0 ? `${number(item.distance_m / 1000, 1)} km` : ""].filter(Boolean).join(" · ");
  const why = item.put_back?.why;
  const action = !editable ? ""
    : item.put_back?.available
      ? `<div class="filters"><button class="btn" type="button" data-put-back="${esc(item.session_id)}">${esc(t("Put back"))}</button></div><p class="sub" role="status" data-edit-status></p>`
      : why ? `<p class="sub">${esc(t(PUT_BACK_WHY[why] || PUT_BACK_WHY.changed))}</p>` : "";
  return `<${tag} class="${cls} is-skipped" data-sport="${esc(sportKey(item.sport))}" data-put-back-box><span class="sport-icon">${sportIcon(sportKey(item.sport))}</span>
    <div><b>${esc(item.title || "")}</b> <span class="chip">${esc(t("Skipped"))}</span>${facts ? `<div class="sub">${esc(facts)}</div>` : ""}${action}</div></${tag}>`;
}

/** The folded "Change" control for session `sessionId` on `day`; no day before `today`. */
export function sessionEditHtml(sessionId, day, today) {
  return `<details class="collapsible sched-edit" name="sched-edit"><summary>${esc(t("Change"))} ${summarySpan(t("Move or skip"))}</summary>
    <div class="filters">
      <label>${esc(t("Move to"))} <input class="btn" type="date" value="${esc(day)}" min="${esc(today)}" data-move-date></label>
      <button class="btn" type="button" data-move="${esc(sessionId)}">${esc(t("Move"))}</button>
      <button class="btn" type="button" data-skip="${esc(sessionId)}">${esc(t("Skip this session"))}</button>
    </div><p class="sub" role="status" data-edit-status></p></details>`;
}

/**
 * Wire the Move, Skip and Put back buttons inside `root` (once). `moved()`, `skipped()` and
 * `putBack()` (default: `skipped`) run after a change went through (to draw the page again);
 * a move and a put-back say so in their status line first.
 */
export function bindSessionEdits(root, { moved = () => {}, skipped = () => {}, putBack = skipped } = {}) {
  root.addEventListener("click", async (event) => {
    const back = event.target.closest("[data-put-back]");
    if (back && root.contains(back)) {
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
      return;
    }
    const button = event.target.closest("[data-move], [data-skip]");
    if (!button || !root.contains(button)) return;
    const box = button.closest(".sched-edit");
    const status = box.querySelector("[data-edit-status]");
    if (button.dataset.skip && !window.confirm(t("Skip this session? It leaves the plan, Garmin and intervals.icu."))) return;
    button.disabled = true;
    try {
      if (button.dataset.move) {
        const date = box.querySelector("[data-move-date]").value;
        await post("plan/session/move", { session_id: button.dataset.move, date });
        status.textContent = t("Moved. The calendar, intervals.icu and Garmin show it within minutes.");
        await moved(button.dataset.move, date);
      } else {
        await post("plan/session/skip", { session_id: button.dataset.skip });
        await skipped(button.dataset.skip);
      }
    } catch (error) {
      status.textContent = t("Not saved: {error}", { error: t(error.message) });
    } finally {
      if (button.isConnected) button.disabled = false;
    }
  });
}
