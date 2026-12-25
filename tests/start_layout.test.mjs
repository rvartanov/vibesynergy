import assert from "node:assert/strict";
import test from "node:test";

import {
  BLOCKS,
  DEFAULT_ORDER,
  arrangedBlocks,
  blockOrder,
  checkinLast,
  columnSplit,
  moveBlock,
  moveVisible,
  leftOut,
  orderChange,
  toggleHidden,
  togglePinned,
} from "../src/vibesynergy/portal/static/js/start_layout.js";

test("no saved order gives the athlete's order, complaints last (#247)", () => {
  assert.deepEqual(blockOrder(undefined), DEFAULT_ORDER);
  assert.deepEqual(DEFAULT_ORDER, ["advice", "checkin", "recovery", "form", "ahead", "day", "complaints"]);
  // Every tile has a short label and a one-line hint for Arrange the start page.
  for (const block of BLOCKS) assert.ok(block.label && block.hint, block.id);
});

test("a check-in filled in for today moves to the bottom", () => {
  assert.deepEqual(checkinLast(DEFAULT_ORDER).at(-1), "checkin");
  assert.deepEqual(checkinLast(DEFAULT_ORDER).slice(0, 2), ["advice", "recovery"]);
  const blocks = arrangedBlocks({}, DEFAULT_ORDER, [], { checkedIn: true });
  assert.deepEqual(blocks.map((b) => b.id).slice(-2), ["complaints", "checkin"]);
  assert.equal(arrangedBlocks({}, DEFAULT_ORDER)[1].id, "checkin");
});

test("tiles without data are left out unless they are pinned; a saved order still wins", () => {
  const empty = ["form", "day", "advice"];
  // Only tiles that may be left out are: the advice stays, empty or not.
  assert.deepEqual([...leftOut({}, empty)], ["form", "day"]);
  assert.deepEqual([...leftOut({ dashboard_pinned: ["day"] }, empty)], ["form"]);
  const saved = { dashboard_order: ["form", ...DEFAULT_ORDER.filter((id) => id !== "form")], dashboard_pinned: ["day"] };
  const blocks = arrangedBlocks(saved, DEFAULT_ORDER, empty);
  assert.equal(blocks[0].id, "form");
  assert.deepEqual(blocks.filter((b) => b.noData).map((b) => b.id), ["form"]);
  assert.equal(arrangedBlocks({}, DEFAULT_ORDER).some((b) => b.noData), false);
  assert.deepEqual(togglePinned(["day"], "form", true), ["form", "day"]);
  assert.deepEqual(togglePinned(["day", "form"], "day", false), ["form"]);
});

test("saved order wins; old and repeated ids are dropped; new tiles keep their place", () => {
  // An order saved before #247 still holds old blocks (body, bests, timeline): dropped.
  const saved = ["week", "body", "advice", "checkin", "recovery", "bests", "upcoming", "day", "timeline", "week"];
  const order = blockOrder(saved);
  // The former "week" and "upcoming" tiles are Ahead now (#463); it keeps the first place.
  assert.deepEqual(order.slice(0, 2), ["ahead", "advice"]);
  // Tiles the saved order doesn't know yet follow the tile before them by default.
  assert.equal(order[order.indexOf("recovery") + 1], "form");
  assert.equal(order.at(-1), "complaints");
  assert.equal(order.length, DEFAULT_ORDER.length);
  assert.equal(new Set(order).size, order.length);
});

test("arranged tiles follow the order, mark hidden ones and keep only what the view can show", () => {
  const blocks = arrangedBlocks(
    { dashboard_order: ["ahead", ...DEFAULT_ORDER.filter((id) => id !== "ahead")], dashboard_hidden: ["advice", "nonsense"] },
    ["advice", "ahead", "day"],
  );
  assert.deepEqual(blocks.map((b) => b.id), ["ahead", "advice", "day"]);
  assert.deepEqual(blocks.map((b) => b.hidden), [false, true, false]);
  assert.equal(blocks[1].wide, true);
});

test("moving up and down, with the edges left alone", () => {
  assert.deepEqual(moveBlock(null, "checkin", -1).slice(0, 2), ["checkin", "advice"]);
  assert.deepEqual(moveBlock(null, "advice", -1), DEFAULT_ORDER);
  assert.deepEqual(moveBlock(null, DEFAULT_ORDER.at(-1), 1), DEFAULT_ORDER);
});

test("moving within the listed tiles skips tiles the view does not show", () => {
  const visible = ["advice", "day", "complaints"];
  const moved = moveVisible(null, visible, "day", -1);
  assert.ok(moved.indexOf("day") < moved.indexOf("advice"));
  assert.deepEqual(moveVisible(null, visible, "complaints", 1), DEFAULT_ORDER);
});

test("hide and show again; default order is stored as nothing", () => {
  assert.deepEqual(toggleHidden(["day"], "form", false), ["form", "day"]);
  assert.deepEqual(toggleHidden(["day", "form"], "day", true), ["form"]);
  assert.equal(orderChange(DEFAULT_ORDER), null);
  assert.deepEqual(orderChange(moveBlock(null, "checkin", -1)).slice(0, 2), ["checkin", "advice"]);
});

test("hiding both former tiles (week and coming up) hides Ahead", () => {
  const both = arrangedBlocks({ dashboard_hidden: ["week", "upcoming"] }, DEFAULT_ORDER);
  assert.equal(both.find((b) => b.id === "ahead").hidden, true);
  const one = arrangedBlocks({ dashboard_hidden: ["week"] }, DEFAULT_ORDER);
  assert.equal(one.find((b) => b.id === "ahead").hidden, false);
});

test("complaints to rate stand right after the check-in and move with it (#911)", () => {
  const ids = (blocks) => blocks.map((b) => b.id);
  const open = arrangedBlocks({}, DEFAULT_ORDER, [], { rateComplaints: true });
  assert.deepEqual(ids(open).slice(0, 3), ["advice", "checkin", "complaints"]);
  assert.deepEqual(open.filter((b) => b.tied).map((b) => b.id), ["complaints"]);
  // Also when a saved order has them elsewhere.
  const saved = { dashboard_order: ["complaints", ...DEFAULT_ORDER.filter((id) => id !== "complaints")] };
  assert.deepEqual(ids(arrangedBlocks(saved, DEFAULT_ORDER, [], { rateComplaints: true })).slice(0, 3), ["advice", "checkin", "complaints"]);
  const done = arrangedBlocks({}, DEFAULT_ORDER, [], { checkedIn: true, rateComplaints: true });
  assert.deepEqual(ids(done).slice(-2), ["checkin", "complaints"]);
  // Without a check-in on the page the saved place counts again.
  assert.equal(ids(arrangedBlocks({ ...saved, dashboard_hidden: ["checkin"] }, DEFAULT_ORDER, [], { rateComplaints: true }))[0], "complaints");
  // Hidden stays hidden, and without a check-in on the page they keep their own place.
  assert.equal(arrangedBlocks({ dashboard_hidden: ["complaints"] }, DEFAULT_ORDER, [], { rateComplaints: true })[2].hidden, true);
  assert.equal(ids(arrangedBlocks({}, ["advice", "form", "complaints"], [], { rateComplaints: true })).at(-1), "complaints");
});

test("the two columns share the blocks by height, in the same order", () => {
  assert.equal(columnSplit([100, 100, 100, 100]), 2);
  assert.equal(columnSplit([100, 100, 100, 900]), 3); // a long last block stands alone
  assert.equal(columnSplit([900, 100, 100]), 1);
  assert.equal(columnSplit([100]), 1);
  assert.equal(columnSplit([]), 0);
});
