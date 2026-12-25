// The start page's blocks: which exist, their default order, and how the saved order
// and hidden blocks (portal prefs dashboard_order / dashboard_hidden, kept on the server) are
// applied. No DOM here, so node --test can check it.
import { N } from "./i18n.js";

// Default order (the athlete's choice, 02-12-2026, #247; the week and what is coming became
// one "Ahead" tile in #463): advice and the check-in first (on a phone they are the first
// screen), then recovery, form, ahead, the day in numbers (another day's page only: today's is
// under Health → Recovery & sleep), and complaints last. A saved order (prefs.dashboard_order) wins over this; a
// check-in that is filled in for today moves to the bottom (checkinLast). Complaints to rate
// today stand right after the check-in and move with it (#911, complaintsAfterCheckin).
// wide: spans the page; the others share the width two by two on a large screen.
// hint: one line in "Arrange the start page" that says what the tile holds.
export const BLOCKS = [
  { id: "advice", label: N("Advice and plan"), hint: N("Today's advice, what is planned and what you did."), wide: true },
  { id: "checkin", label: N("Check-in"), hint: N("How you slept and feel; a note or pain.") },
  { id: "recovery", label: N("Recovery"), hint: N("HRV, sleep and resting heart rate against your usual, and last night.") },
  { id: "form", label: N("Form"), hint: N("Form zone, fitness and fatigue, and the last six weeks.") },
  { id: "ahead", label: N("Ahead"), hint: N("The week against your plan, what comes after it and a new record.") },
  { id: "day", label: N("The day in numbers"), hint: N("Steps, stress, Body Battery, notes and the timeline of another day; today's are under Health."), wide: true },
  { id: "complaints", label: N("Complaints"), hint: N("Your open complaints and today's pain.") },
];

// Blocks that are left out while they have nothing to show, and named in one line at the
// bottom instead. A block the athlete pinned (prefs.dashboard_pinned) stays, empty or not.
export const HIDE_WHEN_EMPTY = ["form", "day"];

/** How many of the blocks with these heights go in the first of two columns, so that the
 * taller column is as short as it can be; the order stays. */
export function columnSplit(heights) {
  const total = heights.reduce((sum, height) => sum + height, 0);
  let best = Math.min(1, heights.length);
  let bestHeight = Infinity;
  let first = 0;
  for (let split = 1; split <= heights.length; split += 1) {
    first += heights[split - 1];
    const tallest = Math.max(first, total - first);
    if (tallest < bestHeight) [best, bestHeight] = [split, tallest];
  }
  return best;
}

export const DEFAULT_ORDER = BLOCKS.map((block) => block.id);
const KNOWN = new Set(DEFAULT_ORDER);
// The two tiles "Ahead" replaced (#463): a saved order or hidden list that names them is read
// as Ahead, so a layout the athlete arranged keeps its place.
const FORMER = { week: "ahead", upcoming: "ahead" };

/**
 * The blocks in the saved order: saved ids first (unknown ones dropped), then any block the
 * saved order doesn't list yet, at its default place relative to the block before it.
 */
export function blockOrder(saved) {
  const order = [];
  for (const raw of Array.isArray(saved) ? saved : []) {
    const id = FORMER[raw] || raw;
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
 * drawn, named in the "not shown" line). `rateComplaints`: the complaints are tiles to rate
 * today; they stay with the check-in (`tied`), wherever the saved order has them.
 */
export function arrangedBlocks(prefs = {}, available = DEFAULT_ORDER, empty = [], { checkedIn = false, rateComplaints = false } = {}) {
  const can = new Set(available);
  const hidden = new Set(Array.isArray(prefs.dashboard_hidden) ? prefs.dashboard_hidden : []);
  // Hidden before: both the week and what was coming, so Ahead is hidden too.
  if (hidden.has("week") && hidden.has("upcoming")) hidden.add("ahead");
  const left = leftOut(prefs, empty);
  const byId = Object.fromEntries(BLOCKS.map((block) => [block.id, block]));
  const order = blockOrder(prefs.dashboard_order);
  const blocks = (checkedIn ? checkinLast(order) : order)
    .filter((id) => can.has(id))
    .map((id) => ({ ...byId[id], hidden: hidden.has(id), noData: left.has(id), ...(rateComplaints && id === "complaints" ? { tied: true } : {}) }));
  return complaintsAfterCheckin(blocks);
}

/** The complaints block that stays with the check-in, if any: not without one on the page. */
export function tiedBlock(blocks) {
  if (!blocks.some((block) => block.id === "checkin" && !block.hidden)) return null;
  return blocks.find((block) => block.tied) || null;
}

/** The blocks with tied complaints right after the check-in; unchanged without either. */
export function complaintsAfterCheckin(blocks) {
  const tied = tiedBlock(blocks);
  if (!tied) return blocks;
  return blocks.filter((block) => block !== tied).flatMap((block) => (block.id === "checkin" ? [block, tied] : [block]));
}

/** The order with the check-in at the bottom: done for today, it makes room (#247). */
export function checkinLast(order) {
  return [...order.filter((id) => id !== "checkin"), ...(order.includes("checkin") ? ["checkin"] : [])];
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
