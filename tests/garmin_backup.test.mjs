import assert from "node:assert/strict";
import test from "node:test";

import { garminBackupHtml, noticeHtml, stateText } from "../src/vibesynergy/portal/static/js/garmin_backup.js";

const key = { state: "ready", expires: "2031-06-14", days_left: 200 };

test("without a key the card has the form and nothing to remove", () => {
  const html = garminBackupHtml({ state: "none", expires: null, days_left: null });
  assert.match(html, /Not set/);
  assert.match(html, /name="garmin_key" type="password"/);
  assert.doesNotMatch(html, /data-remove-garmin-key/);
});

test("a stored key says until when it is ready, without a notice", () => {
  assert.match(stateText(key), /14-06-2031/);
  assert.equal(noticeHtml(key), "");
  assert.match(garminBackupHtml(key), /data-remove-garmin-key/);
});

test("while it stands in the card says what is missing", () => {
  assert.match(noticeHtml({ ...key, state: "active" }), /runs through your backup.*missing for now/);
});

test("a key that ends within a week, ended or was refused asks for a new one", () => {
  assert.match(noticeHtml({ ...key, days_left: 7 }), /ends on 14-06-2031/);
  assert.equal(noticeHtml({ ...key, days_left: 8 }), "");
  assert.match(noticeHtml({ ...key, state: "expired", days_left: -1 }), /has expired/);
  const refused = noticeHtml({ ...key, state: "refused", days_left: 3 });
  assert.match(refused, /no longer accepts/);
  assert.doesNotMatch(refused, /ends on/);
});
