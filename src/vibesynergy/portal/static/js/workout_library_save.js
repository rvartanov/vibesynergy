// "Save to library" on an item sheet (#443, phase 2): the workout of a date becomes one of your
// own in Training → Workouts (a private knowledge-base article, applied at once, with an Undo).
// The date's workout stays as it is. Used by the sheet of a plan workout and by the sheet of a
// calendar item that has its own workout.
import { post } from "./api.js";
import { esc } from "./format.js";
import { language, t } from "./i18n.js";

/** The button and the line that answers it, for the planned session `sessionId`. */
export function libraryBoxHtml(sessionId) {
  return `<div class="item-row" data-library-box data-session="${esc(sessionId)}">
    <button class="btn small" type="button" data-library-save>${esc(t("Save to library"))}</button>
    <p class="item-eff" role="status" data-library-said hidden></p></div>`;
}

/** Make the boxes inside `root` work. */
export function bindLibraryBoxes(root) {
  for (const box of root.querySelectorAll("[data-library-box]")) {
    const said = box.querySelector("[data-library-said]");
    const say = (html) => {
      said.innerHTML = html;
      said.hidden = !html;
    };
    box.addEventListener("click", async (event) => {
      const button = event.target.closest("button");
      if (!button) return;
      if (button.matches("[data-library-save]")) {
        button.disabled = true;
        try {
          const { data } = await post("workouts/from-session", { session_id: box.dataset.session, lang: language() });
          say(`${esc(t("Saved to your library as “{name}”.", { name: data.workout.name }))} <a class="item-link" href="#/workouts">${esc(t("Open the library"))}</a> <button class="btn small" type="button" data-library-undo="${esc(data.change_id)}">${esc(t("Undo"))}</button>`);
          box.querySelector("[data-library-undo]").focus();
        } catch {
          button.disabled = false;
          say(esc(t("Couldn't save to the library. Check your connection and try again.")));
        }
      } else if (button.matches("[data-library-undo]")) {
        button.disabled = true;
        try {
          await post(`changes/kb_change/${button.dataset.libraryUndo}/revert`);
          say(esc(t("Undone.")));
          box.querySelector("[data-library-save]").disabled = false;
          box.querySelector("[data-library-save]").focus();
        } catch {
          say(esc(t("Couldn't undo. It changed again since.")));
        }
      }
    });
  }
}
