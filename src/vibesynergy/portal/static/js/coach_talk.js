// The entry button of a chat function (#382), the same in every place: with a working AI coach a
// quiet button; without one the same button greyed, with its reason and the way to set the AI
// coach up, never hidden (an option that does not fit is greyed with its reason). A share link
// shows nothing: it cannot open the chat.
import { esc } from "./format.js";
import { t } from "./i18n.js";

export const SETTINGS_LINK = "#/coach/settings";
let counter = 0;

/** `attr` is the data attribute the page binds its click handler to (e.g. `data-week-talk="this"`). */
export function coachTalkHtml(meta, label, attr) {
  if (!meta || meta.share) return "";
  const text = esc(label);
  if (meta.coach_chat) return `<button class="linkish" type="button" ${attr}>${text}</button>`;
  const id = `coach-talk-off-${++counter}`;
  return `<span class="coach-talk-off" data-coach-talk-off><button class="linkish" type="button" aria-disabled="true" aria-describedby="${id}">${text}</button>
    <span class="sub" id="${id}">${esc(t("An AI coach is needed for this."))} <a href="${SETTINGS_LINK}">${esc(t("Set up the AI coach"))}</a></span></span>`;
}
