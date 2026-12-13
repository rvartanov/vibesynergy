// Talk about a diary note with the AI coach in the main chat (#382).
import { addDays, esc } from "./format.js";
import { t } from "./i18n.js";

// The notes the chat form offers: those of the last 60 days (functions.DIARY_NOTE_DAYS).
export const NOTE_DAYS = 60;

export function diaryTalkButtonHtml(note, meta) {
  if (!meta || meta.share || !meta.coach_chat || !note?.id) return "";
  if (note.end_date < addDays(meta.today, -NOTE_DAYS)) return "";
  return `<button class="linkish" type="button" data-note-talk="${esc(note.id)}">${esc(t("Discuss with your AI coach"))}</button>`;
}

export function diaryChatRequest(noteId) {
  return { text: t("Let's talk about this diary note."), form: { function: "diary", answers: { note_id: noteId } } };
}

/** Open the chat from a note-talk button inside `host` (one listener, survives redraws). */
export function bindDiaryTalk(host) {
  host.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-note-talk]");
    if (!button || !host.contains(button)) return;
    const { askChat } = await import("./chat.js");
    await askChat(button, diaryChatRequest(button.dataset.noteTalk));
  });
}
