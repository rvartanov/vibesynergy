// Which collapsibles are open on each screen (#960), kept on the server (api/open-parts) so
// every browser and device shows a screen the way you left it, with its Compact or All open
// (#618). Only what you open or close by hand is kept; every other part follows the page's
// default. A shared view starts from the defaults and stores nothing.
//
// A page draws in steps and redraws parts of itself. While it is drawn, and when a part
// arrives for the first time later, the kept state is put on it. After that the page is in
// charge: a form that closes after Save, or a new row that opens, stays as the page drew it.

import { get, post } from "./api.js";
import { keyed } from "./view_memory.js";

// Parts with a default of their own on every visit: rows of a date (today is the open one),
// menus, pickers and one-off forms.
const OWN_DEFAULT = [
  "[data-day] > details", ".wv-workout", ".chats-menu", ".chats-start", ".coach-entry-menu",
  ".change-comment-form", '[name="plan-review-comment"]', '[data-group="plan-review-comment"]',
  "[data-wg-picker]", ".wk-ask", ".wk-from", ".say-more", ".ql-pattern",
  '[name="calendar-actions"]', '[data-group="calendar-actions"]', '[name="release-versions"]', '[data-group="release-versions"]',
].join(", ");

// A link with one of these asks for one part of the page: what the page opens for it wins.
const ASKS = ["section", "open", "edit", "revision", "change", "proposal", "chart", "changed", "week"];

let screens = {};
let stores = false; // false until the kept state is loaded, and in a shared view
let edits = 0;
let queue = Promise.resolve();

let screen = "";
let asked = false;
let drawing = false;
let handled = new WeakSet(); // elements that got their state, or were there before this draw
let seen = new Set(); // keys that got their state since you came to this screen

/** The screen of a route: the page and its tab, without the day, activity or article in it. */
export function screenOf({ name, args = [] }) {
  const tabs = [];
  for (const arg of args.slice(0, name === "settings" ? 2 : 1)) {
    if (!/^[a-z][a-z_-]{0,31}$/.test(arg)) break;
    tabs.push(arg);
  }
  return [name, ...(name === "activity" ? [] : tabs)].join("/");
}

/** Whether a link asks for one part of its page. */
export const asksForPart = (query) => ASKS.some((key) => query?.has(key));

/** Load the kept state, after the changes that are still being saved. A change made while it
 * loads wins. */
export function loadOpenParts() {
  queue = queue.then(async () => {
    const before = edits;
    try {
      const { data } = await get("open-parts");
      stores = true;
      if (edits === before) screens = data;
    } catch {
      // a shared view or no connection: what is known so far, else the page's defaults
    }
  });
  return queue;
}

function keep(change) {
  const { parts, all_open: allOpenNow } = change;
  const entry = (screens[screen] ||= { parts: {} });
  entry.parts ||= {};
  for (const [key, open] of Object.entries(parts || {})) {
    delete entry.parts[key];
    entry.parts[key] = open; // the latest last, as on the server
  }
  if (allOpenNow !== undefined) entry.all_open = allOpenNow;
  edits += 1;
  if (!stores) return;
  const body = { screen, ...change };
  queue = queue.then(() => post("open-parts", body, { keepalive: true })).catch(() => {
    // no connection: it holds until the page is loaded again
  });
}

export const compactOn = () => screens[screen]?.all_open !== true;

/** Compact or All open, chosen by hand; `apply` puts it on the page. */
export function chooseCompact(root, on, apply) {
  keep({ all_open: !on });
  apply();
  // Compact closed all but one part of a group: those are closed from now on.
  const kept = screens[screen].parts;
  const closed = keyed(root).filter(([key, el]) => kept[key] === true && !el.open);
  if (closed.length) keep({ parts: Object.fromEntries(closed.map(([key]) => [key, false])) });
}

/** A page is about to be drawn in `root`. */
export function startScreen(root, route) {
  screen = screenOf(route);
  asked = asksForPart(route.query);
  drawing = true;
  seen = new Set();
  handled = new WeakSet(root.querySelectorAll("details"));
}

/** Put the kept state on the parts of `root` that are new. */
export function applyOpenParts(root) {
  const kept = screens[screen]?.parts || {};
  const all = keyed(root);
  const fresh = new Map();
  for (const [key, el] of all) {
    if (handled.has(el)) continue;
    handled.add(el);
    if (el.matches(OWN_DEFAULT) || (!drawing && seen.has(key))) continue;
    fresh.set(key, el);
  }
  for (const key of fresh.keys()) seen.add(key);
  const siblings = (el) => {
    const group = el.getAttribute("name"); // none in All open: any number may be open
    return group ? all.map(([, other]) => other).filter((other) => other !== el && other.getAttribute("name") === group) : [];
  };
  for (const [key, el] of fresh) if (!asked && kept[key] === false) el.open = false;
  for (const [key, open] of Object.entries(kept)) {
    const el = open && fresh.get(key);
    if (!el || el.open) continue;
    const others = siblings(el).filter((other) => other.open);
    if (asked && others.length) continue;
    for (const other of others) other.open = false;
    el.open = true;
  }
}

/** The page is drawn; parts that arrive later get their state once. */
export function screenDrawn(root) {
  applyOpenParts(root);
  drawing = false;
}

/** Keep what you open and close by hand in `root`. */
export function watchOpenParts(root) {
  root.addEventListener("click", (event) => {
    const summary = event.target.closest?.("summary");
    const details = summary?.parentElement;
    if (!(details instanceof HTMLDetailsElement) || details.matches(OWN_DEFAULT)) return;
    const all = keyed(root);
    const key = all.find(([, el]) => el === details)?.[0];
    if (!key) return;
    const was = details.open;
    const group = details.getAttribute("name");
    const open = group ? all.filter(([, el]) => el !== details && el.open && el.getAttribute("name") === group) : [];
    const on = screen;
    // The browser opens or closes it after this event.
    setTimeout(() => {
      if (details.open === was || on !== screen) return;
      const closed = details.open ? open.map(([other]) => [other, false]) : [];
      keep({ parts: Object.fromEntries([...closed, [key, details.open]]) });
    }, 0);
  }, true);
}
