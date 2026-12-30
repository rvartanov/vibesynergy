// The mini calendar of a calendar's header (#247, rule 41): the weeks of a month as Mondays.
import assert from "node:assert/strict";
import test from "node:test";

globalThis.navigator ??= { language: "en" };

const { monthWeeks } = await import("../src/vibesynergy/portal/static/js/date_picker.js");
const { setLocalisation } = await import("../src/vibesynergy/portal/static/js/format.js");

test("a month's weeks start on the Monday on or before its first day", () => {
  // 01-12-2026 is a Tuesday; 31-12-2026 a Thursday.
  assert.deepEqual(monthWeeks("2026-12-01"), ["2026-11-30", "2026-12-07", "2026-12-14", "2026-12-21", "2026-12-28"]);
});

test("a month that starts on a Monday and needs six rows has them all", () => {
  // 01-06-2026 is a Monday (five rows); 01-08-2026 a Saturday (six rows).
  assert.equal(monthWeeks("2026-06-01")[0], "2026-06-01");
  assert.equal(monthWeeks("2026-06-01").length, 5);
  assert.equal(monthWeeks("2026-08-01").length, 6);
});

test("with the United States region the weeks start on Sunday (#436)", () => {
  setLocalisation({ region: "us" });
  try {
    // 01-12-2026 is a Tuesday: its week starts on Sunday 29-11-2026.
    assert.deepEqual(monthWeeks("2026-12-01"), ["2026-11-29", "2026-12-06", "2026-12-13", "2026-12-20", "2026-12-27"]);
    // The rows that open the week view are the training weeks, from Monday (#1178).
    assert.deepEqual(monthWeeks("2026-12-01", 0), ["2026-11-30", "2026-12-07", "2026-12-14", "2026-12-21", "2026-12-28"]);
  } finally {
    setLocalisation({ region: "nl", chosen: false });
  }
});
