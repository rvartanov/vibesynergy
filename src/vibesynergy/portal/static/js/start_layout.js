// The start page's blocks: which exist, their default order, and how the saved order
// and hidden blocks (portal prefs dashboard_order / dashboard_hidden, kept on the server) are
// applied. No DOM here, so node --test can check it.
import { N } from "./i18n.js";

// Default order (the athlete's choice, 02-12-2026, #247): advice and the check-in first (on a
// phone they are the first screen), then recovery, form, the week, what is coming, the day in
// numbers, and complaints last. A saved order (prefs.dashboard_order) wins over this; a
// check-in that is filled in for today moves to the bottom (checkinLast).
// wide: spans the page; the others share the width two by two on a large screen.
// folded: folded to its key line until opened (prefs.dashboard_expanded remembers that).
// hint: one line in "Arrange the start page" that says what the tile holds.
export const BLOCKS = [
  { id: "advice", label: N("Advice and plan"), hint: N("Today's advice, what is planned and what you did."), wide: true },
  { id: "checkin", label: N("Check-in"), hint: N("How you slept and feel; a note or pain.") },
  { id: "recovery", label: N("Recovery"), hint: N("HRV, sleep and resting heart rate against your usual, and last night."), folded: true },
  { id: "form", label: N("Form"), hint: N("Form zone, fitness and fatigue, and the last six weeks."), folded: true },
  { id: "week", label: N("This week"), hint: N("The week against your plan, and a new record."), folded: true },
  { id: "upcoming", label: N("Coming up"), hint: N("The next three days; open it for the week."), folded: true },
  { id: "day", label: N("The day in numbers"), hint: N("Steps, stress, Body Battery, notes and the timeline."), wide: true, folded: true },
  { id: "complaints", label: N("Complaints"), hint: N("Your open complaints and today's pain.") },
];

// Blocks that are left out while they have nothing to show, and named in one line at the
// bottom instead. A block the athlete pinned (prefs.dashboard_pinned) stays, empty or not.
export const HIDE_WHEN_EMPTY = ["form", "day"];

export const DEFAULT_ORDER = BLOCKS.map((block) => block.id);
const KNOWN = new Set(DEFAULT_ORDER);

/**
 * The blocks in the saved order: saved ids first (unknown ones dropped), then any block the
 * saved order doesn't list yet, at its default place relative to the block before it.
 */
export function blockOrder(saved) {
  const order = [];
  for (const id of Array.isArray(saved) ? saved : []) {
    if (KNOWN.has(id) && !order.includes(id)) order.push(id);
  }
  DEFAULT_ORDER.forEach((id, index) => {
    if (order.includes(id)) return;
    const before = DEFAULT_ORDER.slice(0, index).reverse().find((other) => order.includes(other));
    order.splice(before ? order.indexOf(before) + 1 : 0, 0, id);
  });
  return order;
}

/**
 * [{...block, hidden, noData}] in order, for the blocks this view can show (`available` ids).
 * `empty` lists blocks that have nothing to show now: unless pinned they are `noData` (not
 * drawn, named in the "not shown" line).
 */
export function arrangedBlocks(prefs = {}, available = DEFAULT_ORDER, empty = [], { checkedIn = false } = {}) {
  const can = new Set(available);
  const hidden = new Set(Array.isArray(prefs.dashboard_hidden) ? prefs.dashboard_hidden : []);
  const left = leftOut(prefs, empty);
  const byId = Object.fromEntries(BLOCKS.map((block) => [block.id, block]));
  const order = blockOrder(prefs.dashboard_order);
  return (checkedIn ? checkinLast(order) : order)
    .filter((id) => can.has(id))
    .map((id) => ({ ...byId[id], hidden: hidden.has(id), noData: left.has(id) }));
}

/** The order with the check-in at the bottom: done for today, it makes room (#247). */
export function checkinLast(order) {
  return [...order.filter((id) => id !== "checkin"), ...(order.includes("checkin") ? ["checkin"] : [])];
}

/** Whether `id` is folded now: a block folded by default unless opened, else when folded. */
export function isFolded(prefs = {}, id) {
  const block = BLOCKS.find((item) => item.id === id);
  const list = (key) => (Array.isArray(prefs[key]) ? prefs[key] : []);
  return block?.folded ? !list("dashboard_expanded").includes(id) : list("dashboard_collapsed").includes(id);
}

/** The empty blocks that are left out: those that may be, and that are not pinned. */
export function leftOut(prefs = {}, empty = []) {
  const pinned = new Set(Array.isArray(prefs.dashboard_pinned) ? prefs.dashboard_pinned : []);
  return new Set([...empty].filter((id) => HIDE_WHEN_EMPTY.includes(id) && !pinned.has(id)));
}

/** The pinned list with `id` pinned or not. */
export function togglePinned(pinned, id, pin) {
  const set = new Set(Array.isArray(pinned) ? pinned : []);
  if (pin) set.add(id);
  else set.delete(id);
  return DEFAULT_ORDER.filter((known) => set.has(known));
}

/** The full order with `id` moved one place up (-1) or down (+1); unchanged at an edge. */
export function moveBlock(order, id, step) {
  const list = blockOrder(order);
  const from = list.indexOf(id);
  const to = from + step;
  if (from < 0 || to < 0 || to >= list.length) return list;
  [list[from], list[to]] = [list[to], list[from]];
  return list;
}

/**
 * Move within what the editor shows: `visible` is the order of the blocks this view lists.
 * Swaps `id` with its visible neighbour, so a block the view can't show never makes a move
 * look like it did nothing.
 */
export function moveVisible(order, visible, id, step) {
  const list = blockOrder(order);
  const at = visible.indexOf(id);
  const other = visible[at + step];
  if (at < 0 || other === undefined) return list;
  const a = list.indexOf(id);
  const b = list.indexOf(other);
  [list[a], list[b]] = [list[b], list[a]];
  return list;
}

/** The hidden list with `id` shown or hidden. */
export function toggleHidden(hidden, id, show) {
  const set = new Set(Array.isArray(hidden) ? hidden : []);
  if (show) set.delete(id);
  else set.add(id);
  return DEFAULT_ORDER.filter((known) => set.has(known));
}

/** Prefs changes that store `order`, or clear it when it is the default. */
export function orderChange(order) {
  const list = blockOrder(order);
  return list.join() === DEFAULT_ORDER.join() ? null : list;
}
