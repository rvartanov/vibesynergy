// Look back on a week with the AI coach in the main chat (#382).
import { coachTalkHtml } from "./coach_talk.js";
import { addDays } from "./format.js";
import { t } from "./i18n.js";

/** "this" or "last" for the week starting `start`, else "" (older and later weeks have no review). */
export function weekChoice(start, today) {
  const monday = addDays(today, -((new Date(`${today}T00:00:00Z`).getUTCDay() + 6) % 7));
  if (start === monday) return "this";
  return start === addDays(monday, -7) ? "last" : "";
}

export function weekTalkButtonHtml(start, today, meta) {
  const choice = weekChoice(start, today);
  if (!choice) return "";
  const talk = coachTalkHtml(meta, t("Discuss the week with your AI coach"), `data-week-talk="${choice}"`);
  return talk ? `<p class="wv-talk">${talk}</p>` : "";
}

export function weekChatRequest(choice) {
  return { text: t("Let's review the week."), form: { function: "week", answers: { week: choice } } };
}

/** Open the chat from a week-talk button inside `host` (one listener, survives redraws). */
export function bindWeekTalk(host) {
  host.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-week-talk]");
    if (!button || !host.contains(button)) return;
    const { askChat } = await import("./chat.js");
    await askChat(button, weekChatRequest(button.dataset.weekTalk));
  });
}
