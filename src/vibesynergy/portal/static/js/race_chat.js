// Adjust the plan to a race or event change with the AI coach in the main chat (#382).
import { coachTalkHtml } from "./coach_talk.js";
import { t } from "./i18n.js";

/** The sheet's entry button for a saved, coming race or event of your own that does not repeat. */
export function raceTalkButtonHtml(item, meta) {
  if (!meta || !item?.id || item.runsynergy || item.series_id || item.repeat || item.date < meta.today) return "";
  return coachTalkHtml(meta, t("Discuss the plan with your AI coach"), "data-race-talk");
}

export function raceChatRequest(item) {
  return { text: t("Let's adjust my plan to this race change."), form: { function: "race", answers: { race_id: item.id } } };
}
