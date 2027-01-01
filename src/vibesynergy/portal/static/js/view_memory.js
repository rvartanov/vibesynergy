// Where you were on a page (#340): its open collapsibles and how far you scrolled. Two cases:
//
// - A redraw in place (the automatic refresh when you come back to a data page, #266, or
//   Refresh by hand) keeps the open sections: `openKeys` before, `reopen` after.
// - A browser that throws the page away while you are in another app (a phone discards a
//   background tab or the home-screen app; the next visit loads it anew) gets it back: when
//   the page goes out of view, `rememberView` keeps the route, the open sections and the
//   scroll position in this tab's sessionStorage; the next load of the same route puts them
//   back (`takeView`): after a discard, a reload by hand and back/forward, not when you
//   simply open the page again. Which sections a screen opens with on any later visit, on
//   every device, is open_parts.js (#960). Unsaved input is kept by dirty_forms.js (#266); a form may
//   put it back without asking only after a real discard (`returning()`).
//
// A collapsible is known by its `data-refresh-key`, `data-open-key` or id, else by its title
// (without its live summary line and a count such as "(12)") and how many before it have the
// same title.
import { tabStorage } from "./session_state.js";

const KEY = "vibesynergy-view";
const MAX_AGE_MS = 12 * 60 * 60_000;

function detailsKey(el, seen) {
  const own = el.dataset.refreshKey || el.dataset.openKey || el.id;
  if (own) return own.slice(0, 200);
  const summary = el.querySelector(":scope > summary")?.cloneNode(true);
  for (const live of summary?.querySelectorAll("[data-summary], .sub") || []) live.remove();
  const title = (summary?.textContent || "").replace(/\(\d+\)/g, "").replace(/\s+/g, " ").trim().slice(0, 80);
  const n = seen.get(title) || 0;
  seen.set(title, n + 1);
  return `~${title}#${n}`;
}

/** Every collapsible in `root` with its key: [key, element]. */
export function keyed(root) {
  const seen = new Map();
  return [...root.querySelectorAll("details")].map((el) => [detailsKey(el, seen), el]);
}

/** The keys of the open collapsibles in `root`. */
export function openKeys(root) {
  return keyed(root).filter(([, el]) => el.open).map(([key]) => key);
}

/** Open the collapsibles of `keys` in `root` again; the others drawn open stay as drawn,
 * except in a named group (an accordion), where the remembered one wins. */
export function reopen(root, keys) {
  const want = new Set(keys || []);
  if (!want.size) return;
  const groups = new Set();
  for (const [key, el] of keyed(root)) {
    if (want.has(key) && el.getAttribute("name")) groups.add(el.getAttribute("name"));
  }
  for (const [key, el] of keyed(root)) {
    if (want.has(key)) el.open = true;
    else if (el.open && groups.has(el.getAttribute("name"))) el.open = false;
  }
}

/** Keep where you are on the page in `root` (route, open sections, scroll, and how much a page
 * that loads in parts shows: its `data-view-shown`), for after a reload of this tab. */
export function rememberView(root, storage = tabStorage()) {
  if (!root) return;
  try {
    storage.setItem(KEY, JSON.stringify({ hash: location.hash, y: Math.round(window.scrollY), open: openKeys(root), shown: root.querySelector("[data-view-shown]")?.dataset.viewShown, at: Date.now() }));
  } catch {
    // private mode or full: the page still works
  }
}

function stored(storage) {
  try {
    const found = JSON.parse(storage.getItem(KEY) || "null");
    if (!found || found.hash !== location.hash || Date.now() - Number(found.at || 0) > MAX_AGE_MS) return null;
    return found;
  } catch {
    return null;
  }
}

// Whether the browser threw this tab away and loads it anew (Chrome's document.wasDiscarded).
const discarded = () => Boolean(globalThis.document?.wasDiscarded);

// How this document was loaded ("navigate", "reload", "back_forward"); "" when the browser
// cannot say.
function loadType() {
  try {
    return globalThis.performance?.getEntriesByType?.("navigation")?.[0]?.type || "";
  } catch {
    return "";
  }
}

/** Whether this load comes back to the page you left after the browser threw it away (the
 * same route, kept by `rememberView`): a form may then put its kept input back without
 * asking. Any other load (a reload by hand, opening the page again, a duplicated tab) asks
 * first (#266). */
export function returning(storage = tabStorage()) {
  return discarded() && stored(storage) !== null;
}

const comesBack = () => discarded() || ["reload", "back_forward"].includes(loadType());

/** The collapsibles that were open when you left this page ([] when you simply opened it), for a
 * part that is drawn after `takeView`: ask before the page is drawn. */
export function leftOpen(storage = tabStorage()) {
  return (comesBack() && stored(storage)?.open) || [];
}

/** The kept place for this route ({ y, open }), once; null when there is none or when you
 * simply opened the page again. */
export function takeView(storage = tabStorage()) {
  const found = stored(storage);
  forgetView(storage);
  return found && comesBack() ? found : null;
}

/** What the page in `root` showed of itself (`data-view-shown`) before this drawing of it: a
 * redraw in place, or a load that puts you back where you were. "" when it is opened anew. */
export function shownBefore(root, storage = tabStorage()) {
  const here = root.querySelector("[data-view-shown]");
  if (here) return here.dataset.viewShown;
  return (comesBack() && stored(storage)?.shown) || "";
}

export function forgetView(storage = tabStorage()) {
  try {
    storage.removeItem(KEY);
  } catch {
    // nothing kept
  }
}

/** Scroll back to `y` after a load, and keep it there while the page is still filling up: a
 * page whose lower part (or a card above it) arrives after its first draw is too short to
 * reach `y` at first, and it would stay where the browser clamped it. Stops after a few
 * seconds, when you scroll, touch or type yourself, or when you go to another page. */
export function restoreScroll(y, { win = window, ms = 5000 } = {}) {
  const target = Number(y) || 0;
  win.scrollTo(0, target);
  if (target <= 0 || typeof win.ResizeObserver !== "function") return () => {};
  const doc = win.document;
  const hash = win.location.hash;
  const stops = [];
  const stop = () => {
    for (const undo of stops.splice(0)) undo();
  };
  const settle = () => {
    if (win.location.hash !== hash) return stop();
    if (Math.abs(win.scrollY - target) >= 2) win.scrollTo(0, target);
  };
  const observer = new win.ResizeObserver(settle);
  observer.observe(doc.documentElement);
  if (doc.body) observer.observe(doc.body);
  stops.push(() => observer.disconnect());
  for (const type of ["wheel", "touchstart", "pointerdown", "keydown", "hashchange"]) {
    win.addEventListener(type, stop, { once: true, passive: true });
    stops.push(() => win.removeEventListener(type, stop));
  }
  const timer = win.setTimeout(stop, ms);
  stops.push(() => win.clearTimeout(timer));
  return stop;
}
