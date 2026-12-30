// Back closes a dialog the way Escape does (#1177): its own handler runs, input is asked about.
import assert from "node:assert/strict";
import { test } from "node:test";
import { cancel, closeByBack } from "../src/vibesynergy/portal/static/js/dialog_back.js";

function dialogWith({ handler = () => {}, card = false } = {}) {
  const dialog = new EventTarget();
  Object.assign(dialog, { open: true, dataset: {}, querySelector: () => (card ? {} : null), close: () => { dialog.open = false; } });
  dialog.addEventListener("cancel", handler);
  return dialog;
}

test("closing runs the dialog's own cancel handler, so a caller that waits gets its answer", () => {
  let answered = 0;
  const preview = dialogWith({ handler: (event) => { event.preventDefault(); answered += 1; preview.close(); } });
  assert.equal(closeByBack(preview), true);
  assert.equal(answered, 1);
  // The same after "Close without saving".
  preview.open = true;
  assert.equal(cancel(preview), true);
  assert.equal(answered, 2);
  // One that is busy refuses, and stays.
  const busy = dialogWith({ handler: (event) => event.preventDefault() });
  assert.equal(closeByBack(busy), false);
  assert.equal(closeByBack(dialogWith()), true);
});

test("unsaved input is asked about, or left to the dialog's own question", () => {
  const asked = [];
  const holding = dialogWith({ card: true });
  assert.equal(closeByBack(holding, (dialog) => asked.push(dialog)), false);
  assert.deepEqual([asked.length, holding.open], [1, true]);
  const sheet = dialogWith({ card: true });
  sheet.leave = () => false;
  assert.equal(closeByBack(sheet, () => assert.fail("asked twice")), false);
});
