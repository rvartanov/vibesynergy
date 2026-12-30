// Log in again (#1177): forms without a key of their own do not overwrite each other's input.
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import test from "node:test";

import { identified, loginAddress } from "../src/vibesynergy/portal/static/js/login_again.js";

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
