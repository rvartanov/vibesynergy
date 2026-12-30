// Unsaved input blocks the automatic refresh (#266): the refresh policy, the form routes
// that never reload by themselves, and the dirty flag per form. No DOM needed.
import assert from "node:assert/strict";
import test from "node:test";

import {
  dialogHolds,
  dropForm,
  dropUnsaved,
  holdsInput,
  isDirty,
  keepForm,
  keepUnsaved,
  markClean,
  markDirty,
  noteEdit,
  storedUnsaved,
  watchDialogInput,
} from "../src/vibesynergy/portal/static/js/dirty_forms.js";
import { autoRefreshAllowed, shouldAutoRefresh } from "../src/vibesynergy/portal/static/js/refresh_policy.js";

const minute = 60_000;
const due = { now: 10 * minute, renderedAt: 0, refreshMin: 5, hidden: false, pageAllowed: true, dayChanged: false };

function form(key, { hold = false, free = false } = {}) {
  const el = {
    dataset: { dirtyKey: key },
    hasAttribute: (name) => name === "data-hold-refresh" && hold,
    closest: (selector) => (selector === "form" ? el : selector === "[data-refresh-free], form.filters" && free ? el : null),
  };
  return el;
}

function field(parent) {
  return { closest: (selector) => (selector === "form" ? parent : null) };
}

function view(...forms) {
  return { querySelectorAll: () => forms };
}

function memory() {
  const data = new Map();
  return {
    getItem: (k) => (data.has(k) ? data.get(k) : null),
    setItem: (k, v) => data.set(k, String(v)),
    removeItem: (k) => data.delete(k),
  };
}

test("a dirty page does not refresh, not even across midnight", () => {
  assert.equal(shouldAutoRefresh(due), true);
  assert.equal(shouldAutoRefresh({ ...due, dirty: true }), false);
  assert.equal(shouldAutoRefresh({ ...due, dayChanged: true, dirty: true }), false);
  assert.equal(shouldAutoRefresh({ ...due, dayChanged: true }), true);
});

test("form pages are not in the automatic refresh", () => {
  assert.equal(autoRefreshAllowed("planning", []), true);
  assert.equal(autoRefreshAllowed("planning", ["events"]), true);
  assert.equal(autoRefreshAllowed("planning", ["builder"]), false);
  assert.equal(autoRefreshAllowed("settings", ["system"]), false);
  assert.equal(autoRefreshAllowed("dashboard", []), true);
  assert.equal(autoRefreshAllowed("data", ["data", "sync"]), true);
  assert.equal(autoRefreshAllowed("coach", []), false);
});

test("input in a form marks that form dirty until it is clean again", () => {
  markClean();
  const builder = form("plan-builder");
  const race = form("race-event");
  assert.equal(holdsInput(view(builder, race)), false);
  assert.equal(noteEdit(field(builder)), true);
  assert.equal(isDirty("plan-builder"), true);
  assert.equal(isDirty("race-event"), false);
  assert.equal(holdsInput(view(builder)), true);
  assert.equal(holdsInput(view(race)), false, "only forms in the view count");
  markClean("plan-builder");
  assert.equal(holdsInput(view(builder)), false);
  markDirty("race-event");
  assert.equal(holdsInput(view(race)), true);
  markClean();
  assert.equal(isDirty(), false);
});

test("input outside a form, or in a free form, does not count", () => {
  markClean();
  assert.equal(noteEdit({ closest: () => null }), false);
  assert.equal(noteEdit(field(form("filter", { free: true }))), false);
  assert.equal(noteEdit(null), false);
  assert.equal(isDirty(), false);
});

test("an open editor holds the page without any input", () => {
  markClean();
  assert.equal(holdsInput(view(form("race-event", { hold: true }))), true);
});

test("unsaved input is kept and dropped per form", () => {
  const storage = memory();
  keepUnsaved("plan-builder", { settings: { hours_min: 6 } }, storage);
  assert.deepEqual(storedUnsaved("plan-builder", storage), { settings: { hours_min: 6 } });
  assert.equal(storedUnsaved("race-event", storage), null);
  markDirty("plan-builder");
  dropUnsaved("plan-builder", storage);
  assert.equal(storedUnsaved("plan-builder", storage), null);
  assert.equal(isDirty("plan-builder"), false);
});

test("a storage that throws leaves the page working", () => {
  const broken = { getItem() { throw new Error("blocked"); }, setItem() { throw new Error("full"); }, removeItem() { throw new Error("blocked"); } };
  keepUnsaved("plan-builder", { a: 1 }, broken);
  assert.equal(storedUnsaved("plan-builder", broken), null);
  dropUnsaved("plan-builder", broken);
});

test("a page with several forms keeps and drops each form's input on its own (#247)", () => {
  const storage = memory();
  keepForm("complaints", "complaint-add", [["note", "Synthetic"]], storage);
  keepForm("complaints", "complaint-a1", [["pain", "4"]], storage);
  assert.deepEqual(Object.keys(storedUnsaved("complaints", storage)), ["complaint-add", "complaint-a1"]);
  markDirty("complaint-add");
  dropForm("complaints", "complaint-add", storage);
  assert.deepEqual(storedUnsaved("complaints", storage), { "complaint-a1": [["pain", "4"]] });
  assert.equal(isDirty("complaint-add"), false);
  dropForm("complaints", "complaint-a1", storage);
  assert.equal(storedUnsaved("complaints", storage), null);
});

test("a part that is no form element holds input under its own key", () => {
  markClean();
  const part = { dataset: { dirtyKey: "plan-form" } };
  const root = { querySelectorAll: (q) => (q === ":not(form)[data-dirty-key]" ? [part] : []) };
  assert.equal(holdsInput(root), false);
  markDirty("plan-form");
  assert.equal(holdsInput(root), true);
  markClean("plan-form");
  assert.equal(holdsInput(root), false);
});

test("a dialog holds what was typed in it, until that is stored or the dialog keeps it itself", () => {
  const on = {};
  watchDialogInput({ addEventListener: (type, run) => { on[type] = run; } });
  const dialog = { dataset: {}, querySelector: () => null, contains: () => true };
  const save = { disabled: false };
  const input = (value, keep = false) => ({
    value,
    defaultValue: "",
    closest: (what) => (what === "dialog" ? dialog : what === "form[data-keep]" ? (keep ? {} : null) : { querySelector: () => save }),
  });
  assert.equal(dialogHolds(dialog), false);
  on.input({ target: input("words", true) }); // its form keeps it and offers it back
  on.input({ target: input("") }); // emptied again
  assert.equal(dialogHolds(dialog), false);
  on.input({ target: input("71") });
  assert.equal(dialogHolds(dialog), true);
  save.disabled = true; // stored
  assert.equal(dialogHolds(dialog), false);
  save.disabled = false;
  dialog.dataset.keepsInput = "";
  assert.equal(dialogHolds(dialog), false);
  delete dialog.dataset.keepsInput;
  on.close({ target: dialog });
  assert.equal(dialogHolds(dialog), false);
});
