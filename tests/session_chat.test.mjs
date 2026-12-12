import test from "node:test";
import assert from "node:assert/strict";
import { sessionChatRequest, sessionTalkButtonHtml } from "../src/vibesynergy/portal/static/js/session_chat.js";

const today = "2026-02-02";
const item = { date: "2026-02-03", workout: { session_id: "synthetic-session" }, can: { move: true } };
test("a future planned session opens the session function with its identity", () => {
  assert.match(sessionTalkButtonHtml(item, today), /type="button" data-session-talk/);
  assert.deepEqual(sessionChatRequest(item).form, { function: "session", answers: { session_id: "synthetic-session" } });
});
test("past, today and non-editable sessions have no entry button", () => {
  for (const changed of [{ date: "2026-02-01" }, { date: today }, { can: { move: false } }, { workout: {} }]) {
    assert.equal(sessionTalkButtonHtml({ ...item, ...changed }, today), "");
  }
});
