import test from "node:test";
import assert from "node:assert/strict";
import { diaryChatRequest, diaryTalkButtonHtml } from "../src/vibesynergy/portal/static/js/diary_chat.js";

const meta = { today: "2030-03-06", coach_chat: true };
const note = { id: "note:example", start_date: "2030-03-01", end_date: "2030-03-02", tags: ["sick"] };

test("a note gets a button that opens the diary function with its id", () => {
  assert.match(diaryTalkButtonHtml(note, meta), /type="button" data-note-talk="note:example"/);
  assert.deepEqual(diaryChatRequest(note.id).form, { function: "diary", answers: { note_id: note.id } });
});

test("no button in a share link, without a working coach or for a note the form no longer offers", () => {
  assert.equal(diaryTalkButtonHtml(note, { ...meta, share: {} }), "");
  assert.equal(diaryTalkButtonHtml(note, { ...meta, coach_chat: false }), "");
  assert.equal(diaryTalkButtonHtml({ ...note, end_date: "2029-12-01" }, meta), "");
  assert.equal(diaryTalkButtonHtml({ ...note, id: "" }, meta), "");
});
