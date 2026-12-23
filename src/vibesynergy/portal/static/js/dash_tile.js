// One tile on the start page (#168, #230): a named `<details>` in the group "dash-tiles",
// so only one tile is open at a time (accordion.js, the same as every other accordion).
// Closed, a tile shows its title and one live line with its key figures (the row summary of
// accordion.js: `.sub` with `data-summary`); open, its details.
// The page opens with today's advice until you open or close a tile yourself: that is kept for
// every visit and device (open_parts.js, #960). A link with `?section=<tile>` opens that tile
// instead, and a redraw of the same page keeps the one you had open.
import { oneOpenPerGroup, scrollOnOpen } from "./accordion.js";
import { esc } from "./format.js";

export const TILE_GROUP = "dash-tiles";

// Older links name the start page's former sections (the calendar, the diary).
const SECTION_TILE = { calendar: "ahead", week: "ahead", upcoming: "ahead", diary: "day", today: "advice", plan: "advice" };

/**
 * A tile: `title` (text), `line` (text) or `lineHtml` (already escaped) for the closed
 * line, `body` (html), and the section's class and title id the page and its tests know.
 */
export function tileHtml({ id, title, titleId, line = "", lineHtml = null, body, open = false, className = "", kicker = false }) {
  const shown = lineHtml ?? esc(line);
  return `<section class="card dash-tile ${className}" aria-labelledby="${esc(titleId)}">
    <details class="dash-fold" name="${TILE_GROUP}" data-tile="${esc(id)}" data-open-key="dash-tile-${esc(id)}"${open ? " open" : ""}>
      <summary><h2 id="${esc(titleId)}" class="dash-tile-title${kicker ? " dash-kicker" : ""}">${esc(title)}</h2><span class="sub dash-tile-line" data-summary data-tile-line>${shown}</span></summary>
      <div class="dash-tile-body">${body}</div>
    </details>
  </section>`;
}

/**
 * Which tile opens when the page is drawn: the one a link asks for (`?section=`), else the
 * one that was open on this page before a redraw (`previous`: an id, or "" for none), else
 * the default (today's advice). Only a tile that is on the page.
 */
export function openTileId({ section = null, previous = undefined, shown = [], fallback = "advice" }) {
  const has = (id) => Boolean(id) && shown.includes(id);
  const asked = section ? SECTION_TILE[section] || section : null;
  if (has(asked)) return asked;
  if (previous !== undefined) return has(previous) ? previous : null;
  return has(fallback) ? fallback : null;
}

/** The open tile in `root` now: its id, "" when every tile is closed, undefined when the
 * page shows no tiles (another page, or the first draw). */
export function currentTile(root) {
  const tiles = root?.querySelectorAll?.("details[data-tile]");
  if (!tiles?.length) return undefined;
  return [...tiles].find((el) => el.open)?.dataset.tile ?? "";
}

/** Put a new closed line on tile `id` (a value that arrived later, such as Coming up). */
export function setTileLine(root, id, { text = "", html = null } = {}) {
  const line = root?.querySelector?.(`details[data-tile="${id}"] [data-tile-line]`);
  if (!line) return;
  if (html !== null) line.innerHTML = html;
  else line.textContent = text;
}

/**
 * Bind the tiles in `root`: one open at a time, opening scrolls the tile's title into view at
 * once (both from accordion.js), and `onOpen(id)` runs when a tile is open (a chart that can
 * only be drawn once it can be seen), also for the one drawn open.
 */
export function bindTiles(root, { onOpen = null } = {}) {
  if (!root) return;
  oneOpenPerGroup(root);
  scrollOnOpen(root, "details[data-tile]");
  for (const tile of root.querySelectorAll("details[data-tile]")) {
    if (tile.open) onOpen?.(tile.dataset.tile);
    tile.addEventListener("toggle", () => {
      if (tile.open) onOpen?.(tile.dataset.tile);
    });
  }
}
