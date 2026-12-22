// The service worker's notificationclick (#262): the tapped notification's own page, both
// with the app open in the background and with it closed. Synthetic addresses only.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";

const ORIGIN = "https://portal.example";
const SOURCE = readFileSync(new URL("../src/vibesynergy/portal/static/sw.js", import.meta.url), "utf8");

async function tap(url, windows) {
  const handlers = {};
  const opened = [];
  const stored = new Map();
  const cache = {
    put: async (key, value) => stored.set(key, value),
    match: async (key) => stored.get(key),
  };
  const self = {
    location: { origin: ORIGIN },
    addEventListener: (type, handler) => (handlers[type] = handler),
    clients: { matchAll: async () => windows, openWindow: async (to) => opened.push(to) },
  };
  const context = { self, caches: { open: async () => cache }, URL, Response, setTimeout: (done) => done() };
  vm.runInNewContext(SOURCE, context);
  let done;
  handlers.notificationclick({
    notification: { data: { url }, close: () => {} },
    waitUntil: (promise) => (done = promise),
  });
  await done;
  const pending = stored.get("/__pending-open");
  return { opened, pending: pending && (await pending.json()).url };
}

function backgrounded() {
  const sent = [];
  const went = [];
  return {
    sent,
    went,
    url: `${ORIGIN}/#/dashboard`,
    postMessage: (message) => sent.push({ ...message }),
    focus: async () => {},
    navigate: async (to) => went.push(to),
  };
}

test("an open app is told the page, focused, and navigated when it does not answer", async () => {
  const open = backgrounded();
  const { opened } = await tap(`${ORIGIN}/#/coach/report/12`, [open]);
  assert.deepEqual(open.sent, [{ type: "open", url: `${ORIGIN}/#/coach/report/12` }]);
  assert.deepEqual(open.went, [`${ORIGIN}/#/coach/report/12`]);
  assert.deepEqual(opened, []);
});

test("a closed app opens on the page, which also waits for it", async () => {
  const { opened, pending } = await tap(`${ORIGIN}/#/kb/changes`, []);
  assert.deepEqual(opened, [`${ORIGIN}/#/kb/changes`]);
  assert.equal(pending, `${ORIGIN}/#/kb/changes`);
});

test("another of the portal's names opens the same page here, never that address", async () => {
  const page = await tap("https://other.example/#/inbox", []);
  assert.deepEqual(page.opened, [`${ORIGIN}/#/inbox`]);
  const path = await tap("https://other.example/elsewhere", []);
  assert.deepEqual(path.opened, [`${ORIGIN}/`]);
});
