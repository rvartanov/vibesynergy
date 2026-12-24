// Drafts belong to the signed-in athlete (#677): keys carry the athlete, a different athlete
// on the same tab sweeps the last one's drafts, clearSessionBound removes drafts and the
// pending notification target, and a plain re-sign-in by the same athlete keeps them.
import assert from "node:assert/strict";
import test from "node:test";

import { keepUnsaved, storedUnsaved } from "../src/vibesynergy/portal/static/js/dirty_forms.js";
import {
  clearSessionBound,
  currentAthlete,
  draftKey,
  PENDING_CACHE,
  setAthlete,
} from "../src/vibesynergy/portal/static/js/session_state.js";

function memory() {
  const map = new Map();
  return {
    get length() {
      return map.size;
    },
    key: (i) => [...map.keys()][i] ?? null,
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => void map.set(k, String(v)),
    removeItem: (k) => void map.delete(k),
  };
}

test("keys carry the athlete; the same athlete keeps drafts across a re-sign-in", () => {
  const store = memory();
  setAthlete("7", store);
  assert.equal(draftKey("item-sheet"), "vs:draft:7:item-sheet");
  keepUnsaved("item-sheet", { a: 1 }, store);
  setAthlete("7", store);
  assert.deepEqual(storedUnsaved("item-sheet", store), { a: 1 });
});

test("a different athlete sees none, and the old drafts are swept", () => {
  const store = memory();
  setAthlete("7", store);
  keepUnsaved("plan-form", { a: 1 }, store);
  store.setItem("unrelated", "stays");
  setAthlete("8", store);
  assert.equal(currentAthlete(), "8");
  assert.equal(storedUnsaved("plan-form", store), null);
  assert.equal(store.getItem("unrelated"), "stays");
  assert.equal([...Array(store.length).keys()].map((i) => store.key(i)).some((k) => k.startsWith("vs:draft:7:")), false);
});

test("clearSessionBound removes every draft and the pending target, nothing else", async () => {
  const store = memory();
  setAthlete("7", store);
  keepUnsaved("a", 1, store);
  keepUnsaved("b", 2, store);
  store.setItem("vibesynergy-chat-open", "1");
  const deleted = [];
  await clearSessionBound({ storage: store, caches: { delete: async (name) => deleted.push(name) } });
  assert.equal(storedUnsaved("a", store), null);
  assert.equal(storedUnsaved("b", store), null);
  assert.equal(store.getItem("vibesynergy-chat-open"), "1");
  assert.deepEqual(deleted, [PENDING_CACHE]);
});

test("no athlete (no login, or a missing value) is 'local'", () => {
  setAthlete(undefined, memory());
  assert.equal(draftKey("x"), "vs:draft:local:x");
});

test("drafts from before the athlete prefix are carried over once", () => {
  const store = memory();
  store.setItem("vibesynergy-unsaved:plan-form", JSON.stringify({ at: 1, value: { a: 1 } }));
  store.setItem("vs-workout-draft:run_easy", "{}");
  setAthlete("7", store);
  assert.deepEqual(storedUnsaved("plan-form", store), { a: 1 });
  assert.equal(store.getItem(draftKey("vs-workout-draft:run_easy")), "{}");
  assert.equal(store.getItem("vibesynergy-unsaved:plan-form"), null);
  assert.equal(store.getItem("vs-workout-draft:run_easy"), null);
});

test("clearSessionBound also removes the unsent chat text on the device", async () => {
  const store = memory();
  const local = memory();
  local.setItem("vibesynergy-chat-draft", "half typed");
  local.setItem("vibesynergy-chat-draft-12", "another");
  local.setItem("vibesynergy-theme", "dark");
  await clearSessionBound({ storage: store, local, caches: null });
  assert.equal(local.getItem("vibesynergy-chat-draft"), null);
  assert.equal(local.getItem("vibesynergy-chat-draft-12"), null);
  assert.equal(local.getItem("vibesynergy-theme"), "dark");
});

test("a shared view on the same tab keeps the signed-in athlete's drafts", () => {
  const store = memory();
  setAthlete("7", store);
  keepUnsaved("plan-form", { a: 1 }, store);
  setAthlete(null, store); // behind a share link the portal names no athlete
  assert.equal(currentAthlete(), "shared");
  assert.equal(storedUnsaved("plan-form", store), null); // and the shared view does not see them
  setAthlete("7", store);
  assert.deepEqual(storedUnsaved("plan-form", store), { a: 1 });
  setAthlete(null, store);
  setAthlete("8", store); // another athlete still sweeps them, also after a shared view
  setAthlete("7", store);
  assert.equal(storedUnsaved("plan-form", store), null);
});

test("blocked storage still sets the athlete and never throws", async () => {
  const kept = ["sessionStorage", "localStorage"].map((name) => [name, Object.getOwnPropertyDescriptor(globalThis, name)]);
  for (const [name] of kept) {
    Object.defineProperty(globalThis, name, {
      configurable: true,
      get() {
        throw new Error("SecurityError");
      },
    });
  }
  try {
    assert.doesNotThrow(() => setAthlete("9"));
    assert.equal(currentAthlete(), "9");
    keepUnsaved("plan-form", { a: 1 }); // the form helpers go on without a store too
    assert.equal(storedUnsaved("plan-form"), null);
    await clearSessionBound({ caches: null });
  } finally {
    for (const [name, was] of kept) {
      if (was) Object.defineProperty(globalThis, name, was);
      else delete globalThis[name];
    }
  }
});

test("what was typed behind a share link ends when someone signs in", () => {
  const store = memory();
  setAthlete("7", store);
  setAthlete(null, store);
  keepUnsaved("note", { a: 1 }, store);
  setAthlete("7", store);
  setAthlete(null, store);
  assert.equal(storedUnsaved("note", store), null);
});
