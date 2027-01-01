// Times in the calendar (#1178): the end of a new item, the week's start, the region's clock,
// an item past midnight and the day "today" is.
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import test from "node:test";

globalThis.navigator ??= { language: "en" };
globalThis.window ??= { addEventListener() {}, matchMedia: () => ({ matches: false, addEventListener() {} }) };

const { endFor, filled, workoutBlockHtml } = await import("../src/vibesynergy/portal/static/js/calendar_item.js");
const { clockOfText, isoToday, mondayOf, setLocalisation, weekStartOf } = await import("../src/vibesynergy/portal/static/js/format.js");
const { itemHtml, shownItems, weekViewHtml } = await import("../src/vibesynergy/portal/static/js/week_view.js");
const { clockText } = await import("../src/vibesynergy/portal/static/js/sleep_detail.js");
const { dayViewHtml } = await import("../src/vibesynergy/portal/static/js/day_view.js");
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

// Sunday 27-12 to Sunday 03-01: a run over Sunday's midnight and a party over New Year's.
const day = (date, extra = {}) => ({ date, planned: [], done: [], skipped: [], ...extra });
const nights = {
  today: "2026-12-30",
  editable: true,
  weeks: [],
  week_planned: {},
  races: [],
  events: [
    { date: "2026-12-31", title: "Party", id: "ev1", kind: "other", start_time: "23:30", duration_min: 60, origin: "own" },
    { date: "2026-12-30", title: "Late shift", id: "ev2", kind: "other", start_time: "23:00", duration_min: 60, origin: "own" },
  ],
  days: [
    day("2026-12-27", { done: [{ id: "a1", name: "Night run", sport: "running", moving_s: 3600, start_utc: "2026-12-27T23:30:00Z" }] }),
    ...["2026-12-28", "2026-12-29", "2026-12-30", "2026-12-31", "2027-01-01", "2027-01-02", "2027-01-03"].map((d) => day(d)),
  ],
};
const shown = (date) => shownItems(date, nights, { today: nights.today, timezone: "UTC" }).map((i) => [i.title, i.when ?? null, i.seconds ?? null, Boolean(i.carried)]);

test("an item past midnight shows its real end, and its remainder on the next day only", () => {
  assert.deepEqual(shown("2026-12-31"), [["Party", "23:30–00:30", null, false]]);
  assert.deepEqual(shown("2027-01-01"), [["Party", "00:00–00:30", null, true]]);
  assert.deepEqual(shown("2027-01-02"), []);
  // One that ends at midnight has no remainder.
  assert.equal(shown("2026-12-30")[0][0], "Late shift");
  assert.equal(shown("2026-12-31").length, 1);
  // The hours count on the day it starts.
  assert.deepEqual(shown("2026-12-27"), [["Night run", "23:30–00:30", 3600, false]]);
  assert.deepEqual(shown("2026-12-28"), [["Night run", "00:00–00:30", null, true]]);
});

test("the Day view and the week view show both parts", () => {
  const dayHtml = (date) => dayViewHtml({ date, data: nights, timezone: "UTC" }, { today: nights.today });
  const eve = dayHtml("2026-12-31");
  assert.match(eve, /23:30–00:30/);
  assert.match(eve, /height:864px/); // the line still ends at midnight
  assert.match(dayHtml("2027-01-01"), /top:0px;height:44px[^>]*>.*Party.*00:00–00:30/s);
  const week = weekViewHtml({ start: "2026-12-28", data: nights, timezone: "UTC" }, { today: nights.today });
  const monday = week.split('data-day="2026-12-28"')[1].split("data-day=")[0];
  assert.match(monday, /Night run/);
  assert.doesNotMatch(monday, /1 h|1\.0/);
  assert.doesNotMatch(week, /data-day="2026-12-27"/);
  assert.equal(week.split(">Party<").length - 1, 4); // two rows, and the line of both days while they are closed
});

test("today is the day on the person's clock, also just after midnight", () => {
  const zone = process.env.TZ;
  process.env.TZ = "Europe/Amsterdam";
  try {
    assert.equal(isoToday(new Date("2026-12-31T23:20:00Z")), "2027-01-01"); // 00:20 there
    assert.equal(isoToday(new Date("2026-06-30T22:30:00Z")), "2026-07-01"); // 00:30, summer
  } finally {
    if (zone === undefined) delete process.env.TZ;
    else process.env.TZ = zone;
  }
});

test("no page takes today from the UTC date", () => {
  const root = new URL("../src/vibesynergy/portal/static/js/", import.meta.url);
  const wrong = readdirSync(root, { recursive: true })
    .filter((f) => f.endsWith(".js"))
    .filter((f) => /new Date\(\)\.toISOString\(\)\.slice\(0, 10\)/.test(readFileSync(new URL(f, root), "utf8")));
  assert.deepEqual(wrong, []);
});

test("a race that is proposed on another day still lasts as many days", () => {
  const race = { date: "2027-05-29", end_date: "2027-05-30", name: "Made-up" };
  assert.deepEqual(filled(race, { date: "2027-07-04" }), { ...race, date: "2027-07-04", end_date: "2027-07-05" });
  assert.deepEqual(filled(race, { distance_m: 10000 }), { ...race, distance_m: 10000 });
  assert.equal(filled({ ...race, end_date: null }, { date: "2027-07-04" }).end_date, null);
});

test("only a workout that can go has a Remove button; the plan's own session has Skip", () => {
  const session = { sport: "run", duration_min: 60, session_id: "s9", description: "- 50m 70%", name: "Club" };
  const own = workoutBlockHtml({ session, can_skip: true, can_remove: false });
  assert.doesNotMatch(own, /data-workout-remove/);
  assert.match(own, /data-workout-skip /);
  assert.match(workoutBlockHtml({ session, can_remove: true }), /data-workout-remove/);
  assert.match(workoutBlockHtml({ session }), /data-workout-remove/);
});
