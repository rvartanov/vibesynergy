import assert from "node:assert/strict";
import { test } from "node:test";
import { pageAfterLogin } from "../src/vibesynergy/portal/static/js/login_next.js";

const HERE = "https://app.example.test";

test("a page of the portal opens after logging in", () => {
  for (const page of ["/", "/#/plan", "/login?x=1#y", "/share?a=b"]) {
    assert.equal(pageAfterLogin(page, HERE), page);
  }
  assert.equal(pageAfterLogin("/a/../b", HERE), "/b");
});

test("anything else is the start page", () => {
  const others = [
    null, "", "plan", "https://other.example.test/", "//other.example.test", "/\\other.example.test",
    "/.//other.example.test", "/a/..//other.example.test", "/%2e//other.example.test", "javascript:x",
  ];
  for (const page of others) assert.equal(pageAfterLogin(page, HERE), "/", String(page));
});
