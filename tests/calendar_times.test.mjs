// Times in the calendar (#1178): the end of a new item, the week's start, the region's clock,
// an item past midnight and the day "today" is.
import assert from "node:assert/strict";
import test from "node:test";

globalThis.navigator ??= { language: "en" };

const { endFor } = await import("../src/vibesynergy/portal/static/js/calendar_item.js");
const { mondayOf, setLocalisation, weekStartOf } = await import("../src/vibesynergy/portal/static/js/format.js");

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
