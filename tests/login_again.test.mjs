// Log in again (#1177): forms without a key of their own do not overwrite each other's input.
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import test from "node:test";

import { identified, loginAddress, typed } from "../src/vibesynergy/portal/static/js/login_again.js";

const form = (...names) => ({ dataset: {}, getAttribute: () => null, elements: names.map((name) => ({ name })) });

test("every form of a page has an id of its own, the same after a reload", () => {
  const page = () => ({ querySelectorAll: () => [form("domain"), form("own", "extra"), form("own", "extra")] });
  const ids = identified(page()).map(([id]) => id);
  assert.equal(new Set(ids).size, 3);
  assert.deepEqual(identified(page()).map(([id]) => id), ids);
});

test("the login page gets the whole address, the page part included", () => {
  assert.equal(loginAddress({ pathname: "/", search: "", hash: "#/recovery?x=1" }), "/login?next=%2F%23%2Frecovery%3Fx%3D1");
});

test("a password is not kept, not even while it is shown", () => {
  const field = (name, type, dataset = {}) => ({ name, type, value: "made up", dataset });
  const elements = [field("username", "text"), field("password", "text", { secret: "" }), field("other", "password"), field("photo", "file")];
  assert.deepEqual(typed({ elements }), [["username", "made up"]]);
});

test("a field with only an id is kept too, a password or login code with only an id is not", () => {
  const field = (id, type, more = {}) => ({ id, name: "", type, value: "made up", dataset: {}, dispatchEvent() {}, ...more });
  const kept = typed({ elements: [field("device", "text"), field("work", "checkbox", { checked: true }), field("current", "password"), field("code", "text", { autocomplete: "one-time-code" })] });
  assert.deepEqual(kept, [["device", "made up"], ["work", true]]);
});

test("a file that can show a password marks its password fields", () => {
  const root = new URL("../src/vibesynergy/portal/static/js/", import.meta.url);
  const files = readdirSync(root, { recursive: true }).filter((name) => name.endsWith(".js") && name !== "login.js");
  const showing = files.map((name) => [name, readFileSync(new URL(name, root), "utf8")]).filter(([, code]) => /\.type = .*"password"/.test(code));
  assert.ok(showing.length > 0);
  for (const [name, code] of showing) {
    for (const [tag] of code.matchAll(/<input[^>]*type="password"[^>]*/g)) assert.match(tag, /data-secret/, `${name}: ${tag}`);
  }
});

// Forms that keep "form" as their only name: one on its page, and told apart by `identified`.
const WITHOUT = ["pages/injuries.js", "pages/routes.js", "pages/workouts.js"];

test("every form has a key of its own (dirty_forms.js knows a form by it)", () => {
  const root = new URL("../src/vibesynergy/portal/static/js/", import.meta.url);
  const files = readdirSync(root, { recursive: true }).map((name) => name.replaceAll("\\", "/"));
  const keys = new Map();
  // The login page is no page of the portal: nothing is kept there.
  for (const file of files.filter((name) => name.endsWith(".js") && !["login.js", ...WITHOUT].includes(name))) {
    const code = readFileSync(new URL(file, root), "utf8").replace(/^\s*(\/\/|\*|\/\*).*$/gm, "");
    for (const [tag] of code.matchAll(/<form\b.*/g)) {
      if (/^<form[^>]*(class="[^"]*\bfilters\b|data-refresh-free)/.test(tag)) continue; // not unsaved work
      const key = /^<form.*?\sdata-dirty-key="([^"]+)"/.exec(tag)?.[1] ?? /^<form.*?\sid="([^"]+)"/.exec(tag)?.[1];
      assert.ok(key, `${file}: a form without data-dirty-key: ${tag.slice(0, 80)}`);
      if (!key.includes("${")) assert.ok(!keys.has(key), `${key} is used twice: ${file} and ${keys.get(key)}`);
      keys.set(key, file);
    }
  }
  assert.ok(keys.size > 30);
});
