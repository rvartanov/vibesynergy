import assert from "node:assert/strict";
import test from "node:test";

import { signInUrl } from "../src/vibesynergy/portal/static/js/runsynergy_connect.js";

const ORIGIN = "https://portal.example.com";

test("an https sign-in address is followed", () => {
  const url = "https://runsynergy.example.com/oauth/authorize?state=x";
  assert.equal(signInUrl(url, ORIGIN), url);
});

test("a same-origin address is followed", () => {
  assert.equal(signInUrl("/#/settings/sources", ORIGIN), `${ORIGIN}/#/settings/sources`);
});

test("anything else is refused", () => {
  for (const bad of [
    "http://runsynergy.example.com/oauth/authorize",
    "javascript:alert(1)",
    "data:text/html,hi",
    "https://user:pw@runsynergy.example.com/",
    "",
    null,
  ]) {
    assert.equal(signInUrl(bad, ORIGIN), null, String(bad));
  }
});
