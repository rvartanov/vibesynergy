// Calls to the portal's JSON API. Every response is {data, meta}; errors carry {error}.

import { N, language, t } from "./i18n.js";
import { clearSessionBound, setAthlete } from "./session_state.js";
import { setReading } from "./workout_read.js";

// How a read goes out. In the window of a connected AI app there is no session: the frame
// (ai_frame.js) reads through that app instead.
let send = (target, options) => fetch(target, options);
export function readThrough(read) {
  send = read;
}

// `message` is in the reader's language, so a screen can show it as it is; `english` is the
// server's own text, to compare with and for a bug report.
export class ApiError extends Error {
  constructor(message, code, values) {
    super(t(message, values));
    this.english = message;
    this.code = code; // a stable error code, where the server sends one
    this.values = values; // what the message is about, for a translated text (#91)
  }
}

// The server did not answer (#1177). `unsent`: this write never went out, so nothing was saved;
// otherwise it may have arrived before the connection broke, and nobody knows until it is back.
const LOST = {
  read: N("No connection to the server"),
  unsent: N("There is no connection to the server, so nothing was saved. Try again when the connection is back."),
  unsure: N("The connection to the server was lost, so this is not confirmed as saved. Check it when the connection is back, before you save again."),
};
export class ConnectionError extends ApiError {
  constructor(kind = "read") {
    super(LOST[kind], "no_connection");
  }
}

let lost = false; // the last call got no answer
// What a proxy in front of the server answers when the server itself does not.
const AWAY = new Set([502, 503, 504]);

/** Whether the server answers now. */
export async function serverAnswers(timeoutMs = 5000) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    lost = AWAY.has((await fetch("version", { cache: "no-store", signal: controller.signal })).status);
  } catch {
    lost = true;
  } finally {
    clearTimeout(timer);
  }
  return !lost;
}

// The latest failed calls, for a bug report.
const failed = [];
export function failures() {
  return [...failed];
}
function note(method, path, status, error) {
  failed.unshift({ method, url: path, status, error: String(error).slice(0, 300), at: new Date().toISOString() });
  failed.length = Math.min(failed.length, 20);
}

// `leaving`: the page is going away, so there is no time to ask first.
export async function call(method, path, doFetch, { leaving = false } = {}) {
  // Without a connection a write is not sent at all: then it is certain that nothing was
  // saved. One that was sent is never sent again by itself.
  if (method !== "GET" && !leaving && (lost || globalThis.navigator?.onLine === false) && !(await serverAnswers())) {
    note(method, path, "network", "not sent");
    throw new ConnectionError("unsent");
  }
  let response;
  try {
    response = await doFetch();
    lost = AWAY.has(response.status) && !response.headers?.get("content-type")?.includes("json");
    if (lost) throw new TypeError(`${response.status} ${response.statusText}`);
  } catch (error) {
    note(method, path, "network", error.message);
    if (method !== "GET") newReads(); // it may have arrived all the same
    if (!(error instanceof TypeError)) throw error; // broken off by the page itself
    lost = true;
    throw new ConnectionError(method === "GET" ? "read" : "unsure");
  }
  try {
    return await parse(response);
  } catch (error) {
    note(method, path, response.status, error.english || error.message);
    throw error;
  } finally {
    if (method !== "GET") newReads();
  }
}

// Reads that are on their way, by address: parts of a page that ask for the same thing at the
// same time share one request. Nothing is kept once it is answered, and one that takes longer
// than this is not joined: it may hang, or be older than what the later one is about.
const JOIN_MS = 2000;
const running = new Map();

/** Something changed on the server: a read from now on is a new request, never one that went
 * out before the change. Every write through this file does this itself, and so does every
 * page that is drawn (app.js): opening or refreshing a page reads afresh. */
export function newReads() {
  running.clear();
  changes += 1;
}

let changes = 0;
/** A number that is another one once something changed (`newReads`): a page that finds that
 * after its read knows that the answer may be from before the change. */
export const changeCount = () => changes;

// Each caller gets its own copy, so one that changes it does not change the others'.
function shared(target) {
  let read = running.get(target);
  if (read && Date.now() - read.at < JOIN_MS) {
    read.several = true;
  } else {
    read = { several: false, at: Date.now() };
    running.set(target, read);
    read.reply = ask(target).finally(() => {
      if (running.get(target) === read) running.delete(target);
    });
  }
  return read.reply.then((reply) => (read.several ? structuredClone(reply) : reply));
}

// The server refuses a form's values without a sentence for people (a missing or wrong field).
const BAD_VALUES = N("Something you filled in is missing or not right. Check it and try again.");

export function url(path, params = {}) {
  const query = new URLSearchParams();
  // The server writes some sentences itself (the Dashboard's advice, injury warnings).
  if (language() !== "en") query.append("lang", language());
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    for (const v of Array.isArray(value) ? value : [value]) query.append(key, v);
  }
  const qs = query.toString();
  // Relative, so the portal also works below a path prefix (shared links). A path that has
  // its own query (races/<id>/delete?scope=one) gets the rest after "&".
  return `api/${path}${qs ? `${path.includes("?") ? "&" : "?"}${qs}` : ""}`;
}

async function parse(response) {
  let body = null;
  try {
    body = await response.json();
  } catch {
    // not JSON: fall through to the status message
  }
  // The server says when this session was revoked (logged out elsewhere): its drafts go too.
  // A session that only expired keeps them for the same athlete's next sign-in.
  if (response.status === 401 && body?.code === "session_revoked") clearSessionBound();
  // The login ran out (auth_gate.py): login_again.js shows the way back. Any other 401 is a
  // wrong password or code.
  if (response.status === 401 && (body?.code === "session_revoked" || body?.error === "Log in first.")) {
    globalThis.window?.dispatchEvent?.(new CustomEvent("vibesynergy-login-expired", { detail: { revoked: body.code === "session_revoked" } }));
  }
  if (!response.ok) {
    const message = body?.error || (typeof body?.detail === "string" ? body.detail : null) || (response.status === 422 ? BAD_VALUES : null);
    throw new ApiError(message || `${response.status} ${response.statusText}`, body?.code, body?.values);
  }
  return body;
}

export async function get(path, params, options = {}) {
  const target = url(path, params);
  // One that can be broken off is its caller's own.
  return options.signal || options.timeoutMs ? ask(target, options) : shared(target);
}

async function ask(target, options = {}) {
  const controller = options.timeoutMs ? new AbortController() : null;
  const timer = controller ? setTimeout(() => controller.abort(), options.timeoutMs) : null;
  try {
    return await call("GET", target, () =>
      send(target, {
        cache: "no-store",
        headers: { accept: "application/json" },
        signal: options.signal || controller?.signal,
      }),
    );
  } finally {
    if (timer) clearTimeout(timer);
  }
}

// Writes carry the X-VibeSynergy header; the server refuses writes without it, which stops
// other web pages from triggering actions here.
// `keepalive`: the save goes on when the page is left right after it.
export async function post(path, body = {}, { keepalive = false } = {}) {
  const reply = await call("POST", url(path), () =>
    fetch(url(path), {
      method: "POST",
      keepalive,
      headers: { "content-type": "application/json", "x-vibesynergy": "portal" },
      body: JSON.stringify(body),
    }), { leaving: keepalive },
  );
  // A saved preference answers with all preferences: the cache below is current again.
  if (path === "prefs" && reply?.data) primePrefs(reply);
  // meta() holds the athlete's own zones for reading a workout: a changed threshold shows at once.
  if (path.startsWith("thresholds")) invalidateMeta();
  return reply;
}

// One page of a report as a picture (#219), for the AI to read; the server keeps nothing.
export async function postPage(path, blob, signal) {
  return call("POST", url(path), () =>
    fetch(url(path), {
      method: "POST",
      headers: { "content-type": "image/jpeg", "x-vibesynergy": "portal" },
      body: blob,
      signal,
    }),
  );
}

// Replaces a stored value; same header as post.
export async function put(path, body = {}) {
  return call("PUT", url(path), () =>
    fetch(url(path), {
      method: "PUT",
      headers: { "content-type": "application/json", "x-vibesynergy": "portal" },
      body: JSON.stringify(body),
    }),
  );
}

// A delete: the same header and failure log as a post.
export async function remove(path) {
  return call("DELETE", url(path), () =>
    fetch(url(path), { method: "DELETE", headers: { accept: "application/json", "x-vibesynergy": "portal" } }),
  );
}

// The login's own API (/auth/…, outside api/): the same failure log (for a bug report)
// and error messages as every other call.
export async function auth(method, path, body) {
  const write = method !== "GET";
  return call(method, path, () =>
    fetch(path, {
      method,
      cache: write ? undefined : "no-store",
      credentials: "same-origin",
      headers: write
        ? { "content-type": "application/json", "x-vibesynergy": "portal" }
        : { accept: "application/json" },
      body: write ? JSON.stringify(body || {}) : undefined,
    }),
  );
}

// Today's date, units, sources, the metric catalogue. The age cap follows the page
// refresh setting (at most five minutes) so a one-minute dashboard reload does not keep
// yesterday's date. Callers also drop the cache when the calendar day changes.
const META_MAX_AGE_MS = 5 * 60 * 1000;
let metaMaxAgeMs = META_MAX_AGE_MS;
let metaPromise = null;
let metaAt = 0;

export function setMetaMaxAge(ms) {
  metaMaxAgeMs = ms > 0 ? ms : META_MAX_AGE_MS;
}

export function invalidateMeta() {
  metaPromise = null;
  metaAt = 0;
}

// All preferences (menu, language, start-page blocks, …), asked once for a page load
// instead of by every part that reads them (#208), with the same age cap as meta(). Each
// caller gets its own copy, so one that changes it does not change the others'. Saving a
// preference (post("prefs")) refreshes it; a shared view has none and the call fails.
let prefsPromise = null;
let prefsAt = 0;

function primePrefs(reply) {
  prefsAt = Date.now();
  prefsPromise = Promise.resolve(reply);
}

export function prefs() {
  if (!prefsPromise || Date.now() - prefsAt > metaMaxAgeMs) {
    prefsAt = Date.now();
    prefsPromise = get("prefs").catch((error) => {
      prefsPromise = null;
      throw error;
    });
  }
  return prefsPromise.then((reply) => structuredClone(reply));
}

export function meta() {
  if (!metaPromise || Date.now() - metaAt > metaMaxAgeMs) {
    metaAt = Date.now();
    metaPromise = get("meta")
      .then((reply) => {
        setAthlete(reply?.data?.athlete);
        setReading(reply?.data?.workout_reading);
        return reply;
      })
      .catch((error) => {
      metaPromise = null;
      throw error;
    });
  }
  return metaPromise;
}

// File upload (multipart), with the same write header as post().
export async function upload(path, files, params = {}) {
  const form = new FormData();
  for (const file of files) form.append("files", file, file.name);
  const target = url(path, params);
  return call("POST", target, () => fetch(target, { method: "POST", headers: { "x-vibesynergy": "portal" }, body: form }));
}

