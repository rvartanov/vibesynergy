// Look back on a week with the AI coach in the main chat (#382).
import { addDays, esc } from "./format.js";
import { t } from "./i18n.js";

/** "this" or "last" for the week starting `start`, else "" (older and later weeks have no review). */
export function weekChoice(start, today) {
  const monday = addDays(today, -((new Date(`${today}T00:00:00Z`).getUTCDay() + 6) % 7));
  if (start === monday) return "this";
  return start === addDays(monday, -7) ? "last" : "";
}

export function weekTalkButtonHtml(start, today, meta) {
  const choice = weekChoice(start, today);
  if (!choice || meta?.share || !meta?.coach_chat) return "";
  return `<p class="wv-talk"><button class="linkish" type="button" data-week-talk="${choice}">${esc(t("Discuss the week with your AI coach"))}</button></p>`;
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
