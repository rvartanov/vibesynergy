// Plan a threshold test with the AI coach in the main chat (#382).
import { esc } from "./format.js";
import { t } from "./i18n.js";

export function thresholdTalkButtonHtml(meta) {
  if (!meta || meta.share || !meta.coach_chat) return "";
  return `<p class="zones-talk"><button class="linkish" type="button" data-threshold-talk>${esc(t("Plan a test with your AI coach"))}</button></p>`;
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
