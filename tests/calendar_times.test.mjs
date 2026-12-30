// Times in the calendar (#1178): the end of a new item, the week's start, the region's clock,
// an item past midnight and the day "today" is.
import assert from "node:assert/strict";
import test from "node:test";

globalThis.navigator ??= { language: "en" };
globalThis.window ??= { addEventListener() {}, matchMedia: () => ({ matches: false, addEventListener() {} }) };

const { endFor } = await import("../src/vibesynergy/portal/static/js/calendar_item.js");
const { clockOfText, mondayOf, setLocalisation, weekStartOf } = await import("../src/vibesynergy/portal/static/js/format.js");
const { itemHtml } = await import("../src/vibesynergy/portal/static/js/week_view.js");
const { clockText } = await import("../src/vibesynergy/portal/static/js/sleep_detail.js");
const { fieldLines } = await import("../src/vibesynergy/portal/static/js/chat_changes.js");

test("the end of a new item keeps its length after the start, also past midnight", () => {
  assert.deepEqual(endFor("2026-12-31", 19 * 60, 60), { day: "2026-12-31", time: "20:00" });
  assert.deepEqual(endFor("2026-12-31", 23 * 60 + 30, 60), { day: "2027-01-01", time: "00:30" });
  assert.deepEqual(endFor("2026-12-31", null, 60), { day: "2026-12-31", time: null });
  assert.deepEqual(endFor("2026-12-31", 600, null), { day: "2026-12-31", time: null });
  assert.equal(endFor("", 600, 60), null);
});

test("the month's week follows the region, the training week is Monday to Sunday everywhere", () => {
  // 01-01-2027 is a Friday, 03-01-2027 a Sunday.
  assert.equal(weekStartOf("2027-01-01"), "2026-12-28");
  setLocalisation({ region: "us" });
  try {
    assert.equal(weekStartOf("2027-01-01"), "2026-12-27");
    assert.equal(mondayOf("2027-01-01"), "2026-12-28");
    assert.equal(mondayOf("2027-01-03"), "2026-12-28");
  } finally {
    setLocalisation({ region: "nl", chosen: false });
  }
});

test("a stored time reads in the region's clock, in the week view, the sleep pages and the chat", () => {
  const item = { kind: "other", title: "Club night", time: "19:00", origin: "own" };
  const change = { fields: [{ field: "start_time", from: "09:00", to: "19:30" }] };
  assert.equal(clockOfText("19:30"), "19:30");
  assert.equal(clockOfText("after dinner"), "after dinner");
  assert.equal(clockOfText(null), "");
  assert.match(itemHtml(item, {}), />19:00</);
  assert.equal(clockText(11 * 60 + 4), "23:04");
  setLocalisation({ region: "us" });
  try {
    assert.equal(clockOfText("19:30"), "7:30 PM");
    assert.match(itemHtml(item, {}), />7:00 PM</);
    assert.equal(clockText(11 * 60 + 4), "11:04 PM");
    assert.match(fieldLines(change)[0], /9:00 AM → 7:30 PM$/);
  } finally {
    setLocalisation({ region: "nl", chosen: false });
  }
});
