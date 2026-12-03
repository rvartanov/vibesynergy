// Health → Recovery (#247, #218): each night's HRV against your own normal band.
import assert from "node:assert/strict";
import test from "node:test";

// The page module touches window and document when it loads; a bare stub is enough here.
const noop = () => {};
const stubElement = () => ({ addEventListener: noop, setAttribute: noop, appendChild: noop, style: {}, classList: { add: noop, remove: noop, toggle: noop } });
globalThis.window ??= { addEventListener: noop, matchMedia: () => ({ matches: false, addEventListener: noop }), location: { hash: "" } };
globalThis.document ??= { addEventListener: noop, querySelector: () => null, querySelectorAll: () => [], createElement: stubElement, documentElement: stubElement(), body: stubElement() };
globalThis.localStorage ??= { getItem: () => null, setItem: noop, removeItem: noop };
globalThis.navigator ??= { language: "en" };

const { bandPlace } = await import("../src/vibesynergy/portal/static/js/pages/recovery.js");

test("a night falls below, within or above the band, and has no place without one", () => {
  assert.equal(bandPlace(40, 45, 60), "below");
  assert.equal(bandPlace(45, 45, 60), "within");
  assert.equal(bandPlace(60, 45, 60), "within");
  assert.equal(bandPlace(61, 45, 60), "above");
  assert.equal(bandPlace(50, null, 60), null);
  assert.equal(bandPlace(null, 45, 60), null);
});
