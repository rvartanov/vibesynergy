// Move or skip a planned session while VibeSynergy leads the plan (#247): one control, on
// Plan → Week's coming days and on the day you pick in Plan → Calendar. "Change" folds
// open to a date and Move, or Skip this session (asked first). The plan, intervals.icu and
// Garmin follow within minutes.
import { post } from "./api.js";
import { esc } from "./format.js";
import { t } from "./i18n.js";

/** The folded "Change" control for session `sessionId` on `day`; no day before `today`. */
export function sessionEditHtml(sessionId, day, today) {
  return `<details class="collapsible sched-edit"><summary>${esc(t("Change"))}</summary>
    <div class="filters">
      <label>${esc(t("Move to"))} <input class="btn" type="date" value="${esc(day)}" min="${esc(today)}" data-move-date></label>
      <button class="btn" type="button" data-move="${esc(sessionId)}">${esc(t("Move"))}</button>
      <button class="btn" type="button" data-skip="${esc(sessionId)}">${esc(t("Skip this session"))}</button>
    </div><p class="sub" role="status" data-edit-status></p></details>`;
}

/**
 * Wire the Move and Skip buttons inside `root` (once). `moved()` and `skipped()` run after a
 * change went through (to draw the page again); a move says so in its status line first.
 */
export function bindSessionEdits(root, { moved = () => {}, skipped = () => {} } = {}) {
  root.addEventListener("click", async (event) => {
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
