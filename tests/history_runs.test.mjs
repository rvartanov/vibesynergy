import assert from "node:assert/strict";
import test from "node:test";

globalThis.document ??= { documentElement: { lang: "en", dataset: {} }, addEventListener() {}, querySelector: () => null, querySelectorAll: () => [] };
globalThis.window ??= globalThis;
globalThis.localStorage ??= { getItem: () => null, setItem() {} };
const { fillHtml } = await import("../src/vibesynergy/portal/static/js/pages/history.js");

const run = { id: 3, source: "garmin", name: "garmin", method: "api", status: "done", start: "2020-01-01", end: "2020-03-31", partial: ["2020-02"], total: 3, done: 3, progress: 1, api_off: null };

test("a run whose source gives no history any more greys its button and says why", () => {
  const html = fillHtml({ ...run, source: "strava", api_off: "Import the archive." }, true);
  assert.match(html, /data-action="retry" disabled aria-describedby="fill-3-why"/);
  assert.match(html, /id="fill-3-why">Import the archive\.</);
});

test("another source can still fetch its partial months again, and any run can be cancelled", () => {
  const html = fillHtml(run, true);
  assert.match(html, /data-action="retry">/);
  assert.doesNotMatch(html, /-why/);
  assert.match(fillHtml({ ...run, status: "stuck", api_off: "x" }, true), /data-action="cancel">/);
});
