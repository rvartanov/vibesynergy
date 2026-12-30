// Waiting for a server that does not answer (#1177): calm, only while you look, and once.
import assert from "node:assert/strict";
import { mock, test } from "node:test";
import { connectionLost, whenBack } from "../src/vibesynergy/portal/static/js/connection.js";

const listener = () => {
  const on = {};
  return { on, addEventListener: (type, run) => { on[type] = run; }, removeEventListener: (type) => { delete on[type]; } };
};
const settle = async () => { for (let i = 0; i < 5; i += 1) await Promise.resolve(); };

test("it looks less and less often, not while hidden, and goes on once", async () => {
  mock.timers.enable({ apis: ["setTimeout"] });
  const win = listener();
  const doc = { ...listener(), hidden: false };
  let up = false;
  let looks = 0;
  let back = 0;
  whenBack(() => { back += 1; }, { answers: async () => { looks += 1; return up; }, win, doc });
  for (const seconds of [3, 5, 10, 20, 30, 30]) {
    mock.timers.tick(seconds * 1000 - 1);
    const before = looks;
    mock.timers.tick(1);
    await settle();
    assert.equal(looks, before + 1);
  }
  doc.hidden = true;
  mock.timers.tick(600_000);
  await settle();
  assert.equal(looks, 6);
  doc.hidden = false;
  up = true;
  doc.on.visibilitychange();
  await settle();
  assert.equal(back, 1);
  assert.deepEqual([win.on, doc.on], [{}, {}]);
  mock.timers.reset();
});

test("a part of the app that is missing is only a lost connection when the server is away", async () => {
  const missing = new TypeError("Failed to fetch dynamically imported module: x.js");
  globalThis.fetch = async () => ({ status: 200 });
  assert.equal(await connectionLost(missing), false);
  globalThis.fetch = async () => { throw new TypeError("Failed to fetch"); };
  assert.equal(await connectionLost(missing), true);
  assert.equal(await connectionLost(new Error("x is undefined")), false);
});
