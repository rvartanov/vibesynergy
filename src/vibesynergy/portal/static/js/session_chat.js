// A planned session opens the same main coach chat as the day's advice (#382).
import { esc } from "./format.js";
import { t } from "./i18n.js";

export function sessionTalkButtonHtml(item, today) {
  if (!item.workout?.session_id || !item.can?.move || item.date <= today) return "";
  return `<button class="linkish" type="button" data-session-talk>${esc(t("Change with your AI coach"))}</button>`;
}

export function sessionChatRequest(item) {
  return {
    text: t("Let's change this planned session."),
    // The server resolves the source date afresh from this id; never trust a stale sheet.
    form: { function: "session", answers: { session_id: item.workout.session_id } },
  };
}
