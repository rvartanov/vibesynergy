// The start page's tile (#168, #230): one shared component, one accordion group, one open.
import assert from "node:assert/strict";
import test from "node:test";

const { TILE_GROUP, currentTile, openTileId, tileHtml } = await import("../src/vibesynergy/portal/static/js/dash_tile.js");

test("a tile is a named details: a summary with its heading and one line, then the body", () => {
  const html = tileHtml({ id: "recovery", title: "Recovery", titleId: "dash-recovery-title", className: "dash-recovery", line: "All <normal>", body: "<p>details</p>" });
  assert.ok(html.includes(`<details class="dash-fold" name="${TILE_GROUP}" data-tile="recovery"`), html);
  assert.ok(html.includes('aria-labelledby="dash-recovery-title"'));
  assert.ok(/<summary><h2 id="dash-recovery-title"[^>]*>Recovery<\/h2><span class="sub dash-tile-line" data-summary data-tile-line>All &lt;normal&gt;<\/span><\/summary>/.test(html), html);
  assert.ok(html.includes('<div class="dash-tile-body"><p>details</p></div>'));
  // Closed unless asked; html for the line is taken as it is (already escaped).
  assert.ok(!html.includes(" open"));
  assert.ok(tileHtml({ id: "form", title: "Form", titleId: "t", lineHtml: '<span class="chip">Fresh</span>', body: "", open: true }).includes(' open>'));
  assert.ok(tileHtml({ id: "form", title: "Form", titleId: "t", lineHtml: '<span class="chip">Fresh</span>', body: "" }).includes('<span class="chip">Fresh</span>'));
  // The same group for every tile, so only one is open at a time.
  const two = tileHtml({ id: "a", title: "A", titleId: "a", body: "" }) + tileHtml({ id: "b", title: "B", titleId: "b", body: "" });
  assert.equal((two.match(new RegExp(`name="${TILE_GROUP}"`, "g")) || []).length, 2);
});

test("the page opens with today's advice; a link or a redraw decides otherwise", () => {
  const shown = ["advice", "checkin", "recovery", "form", "ahead", "day"];
  assert.equal(openTileId({ shown }), "advice");
  // ?section= opens that tile; the former sections' names still work.
  assert.equal(openTileId({ section: "form", shown }), "form");
  assert.equal(openTileId({ section: "calendar", shown }), "ahead");
  assert.equal(openTileId({ section: "week", shown }), "ahead");
  assert.equal(openTileId({ section: "upcoming", shown }), "ahead");
  assert.equal(openTileId({ section: "diary", shown }), "day");
  // A tile that is not on the page: the usual default.
  assert.equal(openTileId({ section: "complaints", shown }), "advice");
  // A redraw keeps what was open, also nothing at all.
  assert.equal(openTileId({ previous: "recovery", shown }), "recovery");
  assert.equal(openTileId({ previous: "", shown }), null);
  assert.equal(openTileId({ previous: "gone", shown }), null);
  // The link wins over the redraw.
  assert.equal(openTileId({ section: "form", previous: "recovery", shown }), "form");
  // Advice hidden: nothing opens by itself.
  assert.equal(openTileId({ shown: ["recovery", "form"] }), null);
});

test("the open tile is read from the page", () => {
  const page = (tiles) => ({ querySelectorAll: () => tiles.map(([tile, open]) => ({ open, dataset: { tile } })) });
  assert.equal(currentTile(page([])), undefined);
  assert.equal(currentTile(null), undefined);
  assert.equal(currentTile(page([["advice", false], ["form", true]])), "form");
  assert.equal(currentTile(page([["advice", false]])), "");
});
