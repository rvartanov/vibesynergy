// The one period picker of every chart page (#296): one list of periods, the same markup,
// and the remembered choice per screen.
import assert from "node:assert/strict";
import test from "node:test";

const store = new Map();
globalThis.localStorage = {
  getItem: (key) => (store.has(key) ? store.get(key) : null),
  setItem: (key, value) => store.set(key, String(value)),
  removeItem: (key) => store.delete(key),
};
globalThis.navigator ??= { language: "en" };

const picker = await import("../src/vibesynergy/portal/static/js/period_picker.js");
const { PERIOD_PRESETS, NO_ALL_TIME, allowedPeriod, pagePeriod, periodHash, periodPickerHtml, presetRows, saveStored } = picker;

const TODAY = "2026-11-04";
const ids = (rows) => rows.map(([id]) => id);

test("every chart page offers the same periods, in the same order", () => {
  assert.deepEqual(ids(PERIOD_PRESETS), [
    "last_7d",
    "week",
    "last_14d",
    "last_1m",
    "last_3m",
    "last_6m",
    "ytd",
    "last_12m",
    "all",
    "year",
    "custom",
  ]);
  assert.deepEqual(ids(presetRows()), ids(PERIOD_PRESETS));
});

test("a page leaves out what it cannot show, never the custom range", () => {
  assert.deepEqual(ids(presetRows(NO_ALL_TIME)), ids(PERIOD_PRESETS).filter((id) => id !== "all"));
  assert.ok(ids(presetRows(["custom"])).includes("custom"));
  const html = periodPickerHtml({ id: "period", value: { period: "last_3m" }, today: TODAY, omit: ["all"] });
  assert.ok(!html.includes('value="all"'));
  assert.ok(html.includes('value="last_12m"'));
});

test("the markup is labelled and tells the dates it covers", () => {
  const html = periodPickerHtml({ id: "period", value: { period: "last_7d" }, today: TODAY });
  assert.match(html, /<label>Period <select class="btn" name="period-preset" aria-describedby="period-range">/);
  assert.match(html, /<option value="last_7d" selected>7 days<\/option>/);
  assert.match(html, /id="period-range"/);
  // The year opens a second, labelled choice; the custom range two dates and Apply.
  const year = periodPickerHtml({ id: "period", value: { period: "2025" }, today: TODAY });
  assert.match(year, /name="period-year"/);
  assert.match(year, /<option value="2025" selected>2025<\/option>/);
  const custom = periodPickerHtml({ id: "period", value: { start: "2026-10-01", end: "2026-10-31" }, today: TODAY });
  assert.match(custom, /type="date" name="period-start" value="2026-10-01"/);
  assert.match(custom, /data-apply="period"/);
});

test("a left-out or unknown period gives way to the page's default", () => {
  const fallback = { period: "last_3m" };
  assert.deepEqual(allowedPeriod({ period: "all" }, fallback, ["all"]), fallback);
  assert.deepEqual(allowedPeriod({ period: "nonsense" }, fallback), fallback);
  assert.deepEqual(allowedPeriod({ period: "last_12m" }, fallback, ["all"]), { period: "last_12m" });
  // A page that shows at most so many days: a longer one gives way too, own dates included.
  const most = { maxDays: 400, today: "2026-11-05" };
  assert.deepEqual(allowedPeriod({ start: "2024-01-01", end: "2026-11-05" }, fallback, [], most), fallback);
  assert.deepEqual(allowedPeriod({ start: "2024-01-01" }, fallback, [], most), fallback);
  assert.deepEqual(allowedPeriod({ period: "last_24m" }, fallback, [], most), fallback);
  assert.deepEqual(allowedPeriod({ period: "last_12m" }, fallback, [], most), { period: "last_12m" });
  assert.deepEqual(allowedPeriod({ period: "2025" }, fallback, [], most), { period: "2025" });
  assert.deepEqual(allowedPeriod({ start: "2026-01-01", end: "2026-02-01" }, fallback), { start: "2026-01-01", end: "2026-02-01" });
  assert.deepEqual(allowedPeriod(null, fallback), fallback);
});

test("the address wins, then the last choice on this screen, then the default", () => {
  store.clear();
  const opts = { screen: "form", route: "#/zones/form", today: TODAY, defaultValue: { period: "last_3m" } };
  assert.deepEqual(pagePeriod({ ...opts, query: new URLSearchParams() }).value, { period: "last_3m" });
  saveStored("vibesynergy.period.form", { period: "last_6m" });
  assert.deepEqual(pagePeriod({ ...opts, query: new URLSearchParams() }).value, { period: "last_6m" });
  // Remembered per screen: another page keeps its own.
  assert.deepEqual(pagePeriod({ ...opts, screen: "sleep", query: new URLSearchParams() }).value, { period: "last_3m" });
  assert.deepEqual(pagePeriod({ ...opts, query: new URLSearchParams("period=ytd") }).value, { period: "ytd" });
  // A stored period the page leaves out is not used there.
  saveStored("vibesynergy.period.form", { period: "all" });
  assert.deepEqual(pagePeriod({ ...opts, omit: ["all"], query: new URLSearchParams() }).value, { period: "last_3m" });
});

test("the API gets a named period or two dates", () => {
  const opts = { screen: "x", route: "#/x", today: TODAY, defaultValue: { period: "last_3m" } };
  assert.deepEqual(pagePeriod({ ...opts, query: new URLSearchParams("period=last_12m") }).api(), { period: "last_12m" });
  const custom = pagePeriod({ ...opts, query: new URLSearchParams("start=2026-10-01&end=2026-10-31") });
  assert.deepEqual(custom.api(), { start: "2026-10-01", end: "2026-10-31" });
  assert.deepEqual(custom.range(), { start: "2026-10-01", end: "2026-10-31" });
});

test("the address keeps the page's other choices and leaves the default out", () => {
  const query = new URLSearchParams("sport=run&period=last_6m");
  assert.equal(periodHash("#/zones/form", query, { period: "ytd" }, { period: "last_3m" }), "#/zones/form?sport=run&period=ytd");
  assert.equal(periodHash("#/zones/form", query, { period: "last_3m" }, { period: "last_3m" }), "#/zones/form?sport=run");
  assert.equal(periodHash("#/body", null, { start: "2026-01-01", end: "2026-01-31" }, { period: "last_12m" }), "#/body?start=2026-01-01&end=2026-01-31");
});
