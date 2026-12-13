// Plan a threshold test with the AI coach in the main chat (#382).
import { coachTalkHtml } from "./coach_talk.js";
import { t } from "./i18n.js";

export function thresholdTalkButtonHtml(meta) {
  const talk = coachTalkHtml(meta, t("Plan a test with your AI coach"), "data-threshold-talk");
  return talk ? `<p class="zones-talk">${talk}</p>` : "";
}

export function thresholdChatRequest() {
  return { text: t("Let's plan a threshold test."), form: { function: "threshold", answers: {} } };
}

/** Open the chat from the button inside `host`, if there is one. */
export function bindThresholdTalk(host) {
  const button = host.querySelector("[data-threshold-talk]");
  button?.addEventListener("click", async () => {
    const { askChat } = await import("./chat.js");
    await askChat(button, thresholdChatRequest());
  });
}
