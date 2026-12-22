// Write an activity's name and public text with the AI coach (#665), from the activity page.
import { coachTalkHtml } from "./coach_talk.js";
import { t } from "./i18n.js";

const DAYS = 90; // the activities the chat's form offers (coach_runner/functions.py)

export function textsTalkHtml(activity, meta) {
  if (meta.share || activity.subject_id !== 1 || !activity.group_id
      || activity.local_date > meta.today) return "";
  if ((Date.parse(meta.today) - Date.parse(activity.local_date)) / 86400000 >= DAYS) return "";
  const button = coachTalkHtml(meta, t("Write it with your AI coach"), "data-texts-talk");
  return button && `<p class="wt-talk">${button}</p>`;
}

export function textsChatRequest(id) {
  return { text: t("Write a name and public text for this activity."), form: { function: "texts", answers: { activity_id: id } } };
}
