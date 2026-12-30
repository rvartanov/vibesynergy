// The portal's calls (js/api.js): parts of a page that read the same address at the same time
// share one request, a read after a write is always a new one, and a refusal is shown in the
// reader's language. Made-up answers; no server.
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import test, { beforeEach, mock } from "node:test";

const { get, newReads, post } = await import("../src/vibesynergy/portal/static/js/api.js");
const { setLanguage } = await import("../src/vibesynergy/portal/static/js/i18n.js");

let sent; // every request, with a way to answer it
const answer = (body, status = 200) => ({ ok: status < 400, status, statusText: "Unprocessable Content", json: async () => body });
beforeEach(() => {
  sent = [];
  globalThis.fetch = (target, options) =>
    new Promise((resolve) => sent.push({ target, method: options.method || "GET", reply: (body, status) => resolve(answer(body, status)) }));
});

test("the same read at the same time is one request; each caller has its own copy", async () => {
  const both = Promise.all([get("coach"), get("coach"), get("coach", { day: "2026-11-05" })]);
  assert.deepEqual(sent.map((r) => r.target), ["api/coach", "api/coach?day=2026-11-05"]);
  sent[0].reply({ data: { list: [1] } });
  sent[1].reply({ data: {} });
  const [one, two] = await both;
  one.data.list.push(2);
  assert.deepEqual(two.data.list, [1]);
});

test("an answered read is not kept, and neither is a failed one", async () => {
  const first = get("coach");
  sent[0].reply({ data: 1 });
  await first;
  const second = Promise.all([get("coach").catch((e) => e.message), get("coach").catch((e) => e.message)]);
  sent[1].reply({ error: "no" }, 400);
  assert.deepEqual(await second, ["no", "no"]);
  const third = get("coach");
  assert.equal(sent.length, 3);
  sent[2].reply({ data: 3 });
  assert.equal((await third).data, 3);
});

test("a read after a write is a new request, also while an older one is on its way", async () => {
  const old = get("diary");
  const write = post("diary/note", {});
  sent[1].reply({ data: {} });
  await write;
  const fresh = get("diary");
  assert.equal(sent.length, 3);
  sent[2].reply({ data: "new" });
  assert.equal((await fresh).data, "new");
  sent[0].reply({ data: "old" });
  assert.equal((await old).data, "old");
  // The same when the AI coach, not this page, made the change; the older request that ends
  // does not take the newer one off the list.
  const before = get("diary");
  newReads();
  const after = get("diary");
  sent[3].reply({ data: 1 });
  await before;
  const along = get("diary");
  assert.equal(sent.length, 5);
  sent[4].reply({ data: 2 });
  assert.deepEqual([(await after).data, (await along).data], [2, 2]);
});

test("a read that can be broken off is its caller's own", async () => {
  const mine = get("coach", {}, { signal: new AbortController().signal });
  const other = get("coach");
  assert.equal(sent.length, 2);
  for (const request of sent) request.reply({ data: 1 });
  await Promise.all([mine, other]);
});

test("a refusal is shown in the reader's language; the server's own text stays known", async () => {
  const quiet = globalThis.fetch;
  globalThis.fetch = async () => ({ json: async () => ({ "text is empty": "Vul een tekst in.", "Something you filled in is missing or not right. Check it and try again.": "Er klopt iets niet." }) });
  await setLanguage("nl");
  globalThis.fetch = quiet;
  const refused = post("diary/note", {}).catch((e) => e);
  sent[0].reply({ error: "text is empty" }, 400);
  assert.equal((await refused).message, "Vul een tekst in.");
  assert.equal((await refused).english, "text is empty");
  // A form value the server cannot read: one sentence, not a technical code.
  const bad = post("gear/1/service", {}).catch((e) => e.message);
  sent[1].reply({ detail: [{ type: "string_too_short" }] }, 422);
  assert.equal(await bad, "Er klopt iets niet.");
  await setLanguage("en");
});

test("a read that hangs does not hold up a later one", async () => {
  mock.timers.enable({ apis: ["Date"], now: 1_000_000 });
  try {
    get("recovery").catch(() => {}); // never answered
    mock.timers.tick(500);
    get("recovery").catch(() => {}); // the same page, still loading: shares it
    assert.equal(sent.length, 1);
    mock.timers.tick(2_000);
    const later = get("recovery");
    assert.equal(sent.length, 2);
    sent[1].reply({ data: "here" });
    assert.equal((await later).data, "here");
  } finally {
    mock.timers.reset();
  }
});

test("no screen recognises an error by its message, which is translated", () => {
  const root = new URL("../src/vibesynergy/portal/static/js/", import.meta.url);
  const byMessage = /\[\s*(?:error|problem|exc)\??\.message\s*\]|\b(?:error|problem|exc)\??\.message\s*[!=]==/;
  const found = readdirSync(root, { recursive: true })
    // speech_service.js: its own errors, never from a call to the server.
    .filter((name) => name.endsWith(".js") && name !== "speech_service.js" && byMessage.test(readFileSync(new URL(name, root), "utf8")));
  assert.deepEqual(found, [], "compare error.english instead");
});

test("without a connection a write is not sent and says so; one that broke off is not certain", async () => {
  const calls = [];
  let up = false;
  globalThis.fetch = async (target, options = {}) => {
    calls.push(`${options.method || "GET"} ${target}`);
    if (!up) throw new TypeError("Failed to fetch");
    return answer({ data: {} });
  };
  // Sent, no answer: it may have arrived.
  const unsure = await post("diary/note", {}).catch((e) => e);
  assert.equal(unsure.code, "no_connection");
  assert.match(unsure.message, /not confirmed as saved/);
  // Now it is known that the server is away: only a look, the write stays here.
  const unsent = await post("diary/note", {}).catch((e) => e);
  assert.match(unsent.message, /nothing was saved/);
  assert.deepEqual(calls, ["POST api/diary/note", "GET version"]);
  assert.equal((await get("coach").catch((e) => e)).message, "No connection to the server");
  // Back again: the write goes out once, and later ones without a look first.
  up = true;
  calls.length = 0;
  await post("diary/note", {});
  await post("diary/note", {});
  assert.deepEqual(calls, ["GET version", "POST api/diary/note", "POST api/diary/note"]);
});

test("a proxy that finds no server is no connection; a refusal of the server itself is not", async () => {
  const reply = (type, body) => ({ ...answer(body, 503), headers: { get: () => type } });
  globalThis.fetch = async () => reply("text/html", null);
  assert.equal((await get("coach").catch((e) => e)).code, "no_connection");
  globalThis.fetch = async () => reply("application/json", { error: "Busy." });
  assert.equal((await get("coach").catch((e) => e)).message, "Busy.");
});
