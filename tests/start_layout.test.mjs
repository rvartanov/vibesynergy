import assert from "node:assert/strict";
import test from "node:test";

import {
  BLOCKS,
  DEFAULT_ORDER,
  arrangedBlocks,
  blockOrder,
  checkinLast,
  isFolded,
  moveBlock,
  moveVisible,
  leftOut,
  orderChange,
  toggleHidden,
  togglePinned,
} from "../src/vibesynergy/portal/static/js/start_layout.js";

test("no saved order gives the athlete's order, complaints last (#247)", () => {
  assert.deepEqual(blockOrder(undefined), DEFAULT_ORDER);
  assert.deepEqual(DEFAULT_ORDER, ["advice", "checkin", "recovery", "form", "week", "upcoming", "day", "complaints"]);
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

test("tiles fold by default to their key line; opened ones are remembered", () => {
  assert.equal(isFolded({}, "advice"), false);
  assert.equal(isFolded({}, "checkin"), false);
  assert.equal(isFolded({}, "form"), true);
  assert.equal(isFolded({}, "day"), true);
  assert.equal(isFolded({ dashboard_expanded: ["form"] }, "form"), false);
  assert.equal(isFolded({ dashboard_collapsed: ["advice"] }, "advice"), true);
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
  const saved = ["week", "body", "advice", "checkin", "recovery", "bests", "upcoming", "timeline", "week"];
  const order = blockOrder(saved);
  assert.deepEqual(order.slice(0, 2), ["week", "advice"]);
  // Tiles the saved order doesn't know yet follow the tile before them by default.
  assert.equal(order[order.indexOf("recovery") + 1], "form");
  assert.equal(order[order.indexOf("upcoming") + 1], "day");
  assert.equal(order.length, DEFAULT_ORDER.length);
  assert.equal(new Set(order).size, order.length);
});

test("arranged tiles follow the order, mark hidden ones and keep only what the view can show", () => {
  const blocks = arrangedBlocks(
    { dashboard_order: ["week", ...DEFAULT_ORDER.filter((id) => id !== "week")], dashboard_hidden: ["advice", "nonsense"] },
    ["advice", "week", "day"],
  );
  assert.deepEqual(blocks.map((b) => b.id), ["week", "advice", "day"]);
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
