// Discuss the completed activity in the main coach chat.
import { esc } from "./format.js";
import { t } from "./i18n.js";

export function activityTalkButtonHtml(activity, meta) {
  if (meta.share || !meta.coach_chat || activity.subject_id !== 1 || activity.kind === "coaching"
      || !activity.group_id || activity.local_date > meta.today) return "";
  return `<button class="linkish" type="button" data-activity-talk>${esc(t("Talk it over with your AI coach"))}</button>`;
}

export function activityChatRequest(activity) {
  return { text: t("Talk about this activity."), form: { function: "activity", answers: { activity_id: activity.group_id } } };
}
