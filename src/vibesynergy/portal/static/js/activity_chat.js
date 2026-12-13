// Discuss the completed activity in the main coach chat.
import { coachTalkHtml } from "./coach_talk.js";
import { t } from "./i18n.js";

export function activityTalkButtonHtml(activity, meta) {
  if (meta.share || activity.subject_id !== 1 || activity.kind === "coaching"
      || !activity.group_id || activity.local_date > meta.today) return "";
  return coachTalkHtml(meta, t("Talk it over with your AI coach"), "data-activity-talk");
}

export function activityChatRequest(activity) {
  return { text: t("Talk about this activity."), form: { function: "activity", answers: { activity_id: activity.group_id } } };
}
