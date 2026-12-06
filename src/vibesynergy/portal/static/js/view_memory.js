// Where you were on a page (#340): its open collapsibles and how far you scrolled. Two cases:
//
// - A redraw in place (the automatic refresh when you come back to a data page, #266, or
//   Refresh by hand) keeps the open sections: `openKeys` before, `reopen` after.
// - A browser that throws the page away while you are in another app (a phone discards a
//   background tab or the home-screen app; the next visit loads it anew) gets it back: when
//   the page goes out of view, `rememberView` keeps the route, the open sections and the
//   scroll position in this tab's sessionStorage; the next load of the same route puts them
//   back (`takeView`), also after a reload by hand. Unsaved input is kept by dirty_forms.js
//   (#266); a form can ask `returning()` to put it back without asking.
//
// A collapsible is known by its `data-refresh-key`, `data-open-key` or id, else by its title
// and how many before it have the same title.

const KEY = "vibesynergy-view";
const MAX_AGE_MS = 12 * 60 * 60_000;

function detailsKey(el, seen) {
  const own = el.dataset.refreshKey || el.dataset.openKey || el.id;
  if (own) return own;
  const title = (el.querySelector(":scope > summary")?.textContent || "").replace(/\s+/g, " ").trim().slice(0, 80);
  const n = seen.get(title) || 0;
  seen.set(title, n + 1);
  return `~${title}#${n}`;
}

function keyed(root) {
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

/** Keep where you are on the page in `root` (route, open sections, scroll), for after a
 * reload of this tab. */
export function rememberView(root, storage = globalThis.sessionStorage) {
  if (!root) return;
  try {
    storage.setItem(KEY, JSON.stringify({ hash: location.hash, y: Math.round(window.scrollY), open: openKeys(root), at: Date.now() }));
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

// How this document was loaded: "reload" when you reloaded it yourself. When the browser
// cannot say (no navigation timing), count it as a reload by hand, so the form asks.
function reloadedByHand() {
  if (globalThis.document?.wasDiscarded) return false; // the browser threw the tab away
  try {
    const entry = globalThis.performance?.getEntriesByType?.("navigation")?.[0];
    return !entry || entry.type === "reload";
  } catch {
    return true;
  }
}

/** Whether this load comes back to the page you left (the same route, kept by
 * `rememberView`) without you reloading it: a form may then put its kept input back without
 * asking. After a reload by hand the form still asks (#266). */
export function returning(storage = globalThis.sessionStorage) {
  return stored(storage) !== null && !reloadedByHand();
}

/** The kept place for this route ({ y, open }), once; null when there is none. */
export function takeView(storage = globalThis.sessionStorage) {
  const found = stored(storage);
  forgetView(storage);
  return found;
}

export function forgetView(storage = globalThis.sessionStorage) {
  try {
    storage.removeItem(KEY);
  } catch {
    // nothing kept
  }
}
