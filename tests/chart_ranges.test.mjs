// Charts coloured by range (#218): which limit a value crossed, the points drawn past a
// limit, and the key that names each limit. Limits here are made up; real ones come from
// the server (query/chart_ranges.py).
import assert from "node:assert/strict";
import test from "node:test";

const noop = () => {};
const stubElement = () => ({ addEventListener: noop, setAttribute: noop, appendChild: noop, style: {}, classList: { add: noop, remove: noop, toggle: noop } });
globalThis.window ??= { addEventListener: noop, matchMedia: () => ({ matches: false, addEventListener: noop }), location: { hash: "" } };
globalThis.document ??= { addEventListener: noop, querySelector: () => null, querySelectorAll: () => [], createElement: stubElement, documentElement: stubElement(), body: stubElement() };
globalThis.localStorage ??= { getItem: () => null, setItem: noop, removeItem: noop };
globalThis.navigator ??= { language: "en" };
globalThis.getComputedStyle ??= () => ({ getPropertyValue: (name) => `[${name}]` });

const { crossedLimit, limitKeyHtml, limitLines, markLimits } = await import("../src/vibesynergy/portal/static/js/charts.js");

const pain = {
  worse: "higher",
  limits: [
    { at: 3, op: ">=", tone: "warning", rule: "pain_flag" },
    { at: 7, op: ">=", tone: "danger", rule: "pain_refuse" },
  ],
};
const sleep = { worse: "lower", limits: [{ at: 21600, op: "<", tone: "danger", rule: "short_sleep" }] };
const ready = { worse: "lower", limits: [{ at: 25, op: "<=", tone: "danger", rule: "low_readiness" }] };

test("a value takes the strictest limit it crossed", () => {
  assert.equal(crossedLimit(2, pain), null);
  assert.equal(crossedLimit(3, pain).rule, "pain_flag");
  assert.equal(crossedLimit(6, pain).tone, "warning");
  assert.equal(crossedLimit(7, pain).tone, "danger");
  assert.equal(crossedLimit(10, pain).rule, "pain_refuse");
});

test("lower is worse: under, and at-or-under, as the limit says", () => {
  assert.equal(crossedLimit(21600, sleep), null);
  assert.equal(crossedLimit(21599, sleep).rule, "short_sleep");
  assert.equal(crossedLimit(25, ready).rule, "low_readiness");
  assert.equal(crossedLimit(26, ready), null);
});

test("no value or no range is never past a limit", () => {
  assert.equal(crossedLimit(null, pain), null);
  assert.equal(crossedLimit(Number.NaN, pain), null);
  assert.equal(crossedLimit(9, null), null);
  assert.equal(crossedLimit(9, { worse: "higher", limits: [] }), null);
});

test("points past a limit get the range's colour and a triangle; the rest stay as they are", () => {
  const data = markLimits([2, null, 5, 8], pain);
  assert.equal(data[0], 2);
  assert.equal(data[1], null);
  assert.deepEqual(data[2], { value: 5, symbol: "triangle", symbolSize: 10, itemStyle: { color: "[--msg-warning]" } });
  assert.equal(data[3].itemStyle.color, "[--msg-danger]");
  const pairs = markLimits([[1, 4], [2, 1]], pain, (d) => d[1]);
  assert.deepEqual(pairs[0].value, [1, 4]);
  assert.deepEqual(pairs[1], [2, 1]);
  assert.deepEqual(markLimits([9], null), [9]);
});

test("each limit is a dashed line in its colour; no range, no lines", () => {
  const lines = limitLines(pain);
  assert.deepEqual(lines.data.map((d) => d.yAxis), [3, 7]);
  assert.equal(lines.data[1].lineStyle.color, "[--msg-danger]");
  assert.equal(lines.data[0].lineStyle.type, "dashed");
  assert.equal(limitLines(undefined), undefined);
});

test("the key names every limit with the triangle and where it starts", () => {
  const html = limitKeyHtml(pain, (v) => `${v}/10`);
  assert.match(html, /▲ Pain: weigh it before hard work \(from 3\/10\)/);
  assert.match(html, /▲ Pain: rest or very easy \(from 7\/10\)/);
  assert.match(html, /var\(--msg-danger\)/);
  assert.match(limitKeyHtml(sleep, () => "6:00"), /Short night \(under 6:00\)/);
  assert.match(limitKeyHtml(ready, String), /Low readiness \(25 or lower\)/);
  assert.equal(limitKeyHtml(null), "");
});
