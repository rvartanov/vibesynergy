import assert from "node:assert/strict";
import test from "node:test";

import { addDays, clockOfMinutes, dayDateTime, parseClock, setLocalisation, longDate, monthName, monthYear, parseDay, shortDate, shortDay, userDate, weekday, weekdayName } from "../src/vibesynergy/portal/static/js/format.js";

test("a missing date is a dash, never an exception", () => {
  // Planning & progress crashed on longDate(null) for a user without a plan.
  for (const missing of [null, undefined, "", "not-a-date"]) {
    assert.ok(Number.isNaN(parseDay(missing).getTime()), String(missing));
    for (const text of [longDate, shortDay, weekday, monthName, monthYear]) assert.equal(text(missing), "—", `${text.name}(${missing})`);
    assert.equal(addDays(missing, 1), "");
  }
  assert.equal(shortDate(null), "–");
  assert.equal(dayDateTime(null), "–");
  assert.equal(dayDateTime("not-a-moment"), "—");
});

test("a real date still parses as before", () => {
  assert.equal(parseDay("2026-09-25").toISOString(), "2026-09-25T00:00:00.000Z");
  assert.equal(parseDay("2026-09-25T10:00:00").toISOString(), "2026-09-25T00:00:00.000Z");
  assert.equal(addDays("2026-09-30", 1), "2026-10-01");
});

// #373: day-month-year everywhere; the weekday in front where the day matters, short in lists
// and tight rows, in full where there is room. Same output as core/user_datetime.py.
test("dates are day-month-year with the weekday in front, in English", () => {
  // Two digits for day and month (#387), also with a weekday.
  assert.equal(userDate("2026-12-09"), "09-12-2026");
  assert.equal(shortDay("2026-12-09"), "Wed 09-12-2026");
  assert.equal(longDate("2026-12-09"), "Wednesday 09-12-2026");
  assert.equal(dayDateTime("2026-12-09T08:05:00Z"), "Wed 09-12-2026 09:05");
  assert.equal(userDate("2026-11-12"), "12-11-2026");
  assert.equal(shortDate("2026-09-05"), "05-09-2026");
  assert.equal(shortDay("2026-11-12"), "Thu 12-11-2026");
  assert.equal(longDate("2026-11-12"), "Thursday 12-11-2026");
  assert.equal(weekday("2026-11-15"), "Sun");
  assert.equal(weekdayName(0), "Mon");
  assert.equal(weekdayName(6, { long: true }), "Sunday");
  // 18:30 UTC is 19:30 in Amsterdam in November.
  assert.equal(dayDateTime("2026-11-12T18:30:00Z"), "Thu 12-11-2026 19:30");
  assert.equal(dayDateTime("2026-11-12T18:30:00Z", "Europe/Amsterdam", { long: true }), "Thursday 12-11-2026 19:30");
  // Late in the evening in UTC is already the next day in Amsterdam: the weekday follows.
  assert.equal(dayDateTime("2026-11-12T23:30:00Z"), "Fri 13-11-2026 00:30");
});

test("a typed clock time reads in any form, and shows in the region's clock (#424 phase b)", () => {
  for (const [typed, minutes] of [["19:30", 1170], ["19.30", 1170], ["1930", 1170], ["7:30 PM", 1170], ["7 pm", 1140], ["12 am", 0], ["07:05", 425], ["9", 540]]) {
    assert.equal(parseClock(typed), minutes, typed);
  }
  for (const bad of ["", "24:00", "19:60", "13 pm", "abc", null]) assert.equal(parseClock(bad), null, String(bad));
  setLocalisation({ region: "nl" });
  assert.equal(clockOfMinutes(1170), "19:30");
  assert.equal(clockOfMinutes(425), "07:05");
  setLocalisation({ region: "nl", clock: "12" });
  assert.equal(clockOfMinutes(1170), "7:30 PM");
  setLocalisation({ region: "nl" });
  assert.equal(clockOfMinutes(null), "");
});
