// Accordions: a group of `<details name="…">` keeps one item open at a time (#247).
// Browsers with exclusive `<details name>` do this themselves; this listener does the same
// where they don't, for every named group inside `root`. Bound once per root.

import { esc } from "./format.js";

// The one-line summary of a closed row (#334): a muted line after its title.
// The first words of a longer text, for a summary line.
export function shortText(text, max = 60) {
  const one = String(text ?? "").replace(/\s+/g, " ").trim();
  return one.length > max ? `${one.slice(0, max - 1).trimEnd()}…` : one;
}

// A workout description in one line: its first lines, for the closed "Workout details".
export function workoutLine(description) {
  const lines = String(description ?? "").split("\n").map((l) => l.replace(/^[-*•\s]+/, "").trim()).filter(Boolean);
  return shortText(lines.slice(0, 3).join(" · "));
}

export const summarySpan = (text, attr = "data-summary") => `<span class="sub" ${attr}>${esc(text)}</span>`;

const bound = new WeakSet();

// Compact or All open (#618), per screen and per device. Compact: at most one part of a group
// open (the default). All open: any number. The browser itself closes the others of a
// `<details name>` group, so All open takes the name off (kept in `data-group`) and Compact
// puts it back. The More menu is outside this: its sections stay one at a time.
const COMPACT_KEY = "vibesynergy.compact.";
const OUTSIDE = ".more-menu";
let compact = true;

export function compactFor(page) {
  try {
    return globalThis.localStorage?.getItem(COMPACT_KEY + page) !== "all";
  } catch {
    return true;
  }
}

export function rememberCompact(page, on) {
  try {
    if (on) globalThis.localStorage?.removeItem(COMPACT_KEY + page);
    else globalThis.localStorage?.setItem(COMPACT_KEY + page, "all");
  } catch {
    // Storage blocked: the choice holds until the page is left.
  }
}

const parts = (root) => [...root.querySelectorAll("details[name], details[data-group]")].filter((d) => !d.closest(OUTSIDE));

/** Apply the mode to the parts in `root`; true when there are any collapsible parts. */
export function applyCompact(root, on = compact) {
  compact = on;
  const all = parts(root);
  for (const d of all) {
    if (on) {
      if (d.dataset.group) d.setAttribute("name", d.dataset.group);
      delete d.dataset.group;
    } else if (d.hasAttribute("name")) {
      d.dataset.group = d.getAttribute("name");
      d.removeAttribute("name");
    }
  }
  if (on) {
    const seen = new Set();
    for (const d of all) {
      const group = d.getAttribute("name");
      if (!d.open || !group) continue;
      if (seen.has(group)) d.open = false;
      else seen.add(group);
    }
  }
  return all.length > 0;
}

export function oneOpenPerGroup(root = document) {
  if (bound.has(root)) return;
  bound.add(root);
  root.addEventListener("toggle", (event) => {
    const opened = event.target;
    if (!(opened instanceof HTMLDetailsElement) || !opened.open) return;
    const group = opened.getAttribute("name");
    if (!group) return;
    if (!compact && !opened.closest(OUTSIDE)) return;
    for (const other of root.querySelectorAll("details[name][open]")) {
      if (other !== opened && other.getAttribute("name") === group) other.open = false;
    }
  }, true);
}

// The one key of `keys` to draw open: the first of them that `open` holds, else none.
export function firstOpen(keys, open) {
  return keys.find((k) => open?.has?.(k)) ?? null;
}

// Opening a row by hand scrolls it to the top when its title is not in view (#334): closing
// the open one above it can push the new one out of sight. Only rows matching `selector`,
// only when the athlete opened it (a click or Enter/Space on its summary), never when a
// redraw opens one. The html's scroll-padding keeps it clear of the sticky header.
const scrolling = new WeakMap();

export function scrollOnOpen(root = document, selector = "details") {
  if (!scrolling.has(root)) scrolling.set(root, new Set());
  const selectors = scrolling.get(root);
  if (selectors.has(selector)) return;
  selectors.add(selector);
  let clicked = null;
  root.addEventListener("click", (event) => {
    const summary = event.target.closest?.("summary");
    const details = summary?.parentElement;
    if (details instanceof HTMLDetailsElement && details.matches(selector) && summary === details.querySelector(":scope > summary")) clicked = details;
  }, true);
  root.addEventListener("toggle", (event) => {
    const opened = event.target;
    if (opened !== clicked) return;
    clicked = null;
    if (!opened.open) return;
    requestAnimationFrame(() => {
      const summary = opened.querySelector(":scope > summary") || opened;
      const box = summary.getBoundingClientRect();
      const pad = parseFloat(getComputedStyle(document.documentElement).scrollPaddingTop) || 0;
      if (box.top >= pad && box.bottom <= window.innerHeight) return; // already in view
      // Scroll the page itself, at once. Not scrollIntoView, smooth: on a phone that also
      // moves the visual viewport (keyboard open, zoomed) and, in Firefox for Android, can
      // leave the fixed bottom bar floating above the screen's edge until a reload.
      window.scrollTo({ top: window.scrollY + box.top - pad, behavior: "instant" });
    });
  }, true);
}
