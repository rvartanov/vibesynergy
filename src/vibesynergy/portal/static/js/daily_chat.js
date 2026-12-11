// Today's advice and the morning check-in as a conversation (#382): the advice and the
// check-in only open the main chat with the function "daily" active and a first line in the
// athlete's name; the coach answers there, and he can reply in words or with the small form
// (time today, how he feels) it may ask. One handler for every place a button shows
// (start page, Coach page, check-in), found by its data attribute.
import { N, t } from "./i18n.js";
import { esc } from "./format.js";

const TOPICS = {
  advice: [N("Talk it over"), N("Let's talk about today's advice.")],
  checkin: [N("Talk about it with your AI coach"), N("Let's talk about my check-in.")],
};

/** A quiet button that opens the conversation about today (``topic``: advice or checkin). */
export function talkButtonHtml(topic = "advice") {
  return `<button class="linkish" type="button" data-daily-talk="${esc(topic)}">${esc(t(TOPICS[topic][0]))}</button>`;
}

if (typeof document !== "undefined" && document.documentElement?.dataset && !document.documentElement.dataset.dailyTalkBound) {
  document.documentElement.dataset.dailyTalkBound = "1";
  document.addEventListener("click", async (event) => {
    const button = event.target.closest?.("[data-daily-talk]");
    if (!button) return;
    const topic = TOPICS[button.dataset.dailyTalk] ? button.dataset.dailyTalk : "advice";
    button.disabled = true;
    button.closest("dialog")?.close(); // quick add: the chat opens on the page underneath
    try {
      const { askChat } = await import("./chat.js");
      await askChat(button, { text: t(TOPICS[topic][1]), form: { function: "daily", answers: {} } });
    } finally {
      button.disabled = false;
    }
  });
}
