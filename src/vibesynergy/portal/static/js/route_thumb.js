// A small route map for a card in the activities list: the map tiles the activity page uses
// (through the portal's own tile cache), laid out as plain images, with the route drawn over
// them in SVG. No map library and no WebGL, so a page of fifty cards stays light; the route
// is fetched only when its card comes into view (api/activity-route), and a card without a
// route loses its map box.
import { get } from "./api.js";
import { esc } from "./format.js";
import { t } from "./i18n.js";

const TILE = 256;
const HEIGHT = 168;
const PAD = 14;
const MAX_ZOOM = 16;

/** The map box for activity `id`, filled in later by mountRouteThumbs. */
export function routeThumbHtml(id) {
  return `<div class="act-map" data-route-for="${esc(id)}" role="img" aria-label="${esc(t("Route map"))}" hidden></div>`;
}

// Web Mercator: degrees to world pixels at zoom z.
function project(lat, lon, z) {
  const scale = TILE * 2 ** z;
  const sin = Math.sin((lat * Math.PI) / 180);
  return [((lon + 180) / 360) * scale, (0.5 - Math.log((1 + sin) / (1 - sin)) / (4 * Math.PI)) * scale];
}

/** The tiles and the route's points in the box's own pixels, for a box of width x height. */
export function layout(route, width, height = HEIGHT, maxZoom = MAX_ZOOM) {
  let z = maxZoom;
  let pts = [];
  for (; z >= 1; z--) {
    pts = route.map(([lat, lon]) => project(lat, lon, z));
    const xs = pts.map((p) => p[0]);
    const ys = pts.map((p) => p[1]);
    if (Math.max(...xs) - Math.min(...xs) <= width - 2 * PAD && Math.max(...ys) - Math.min(...ys) <= height - 2 * PAD) break;
  }
  const xs = pts.map((p) => p[0]);
  const ys = pts.map((p) => p[1]);
  const left = (Math.min(...xs) + Math.max(...xs)) / 2 - width / 2;
  const top = (Math.min(...ys) + Math.max(...ys)) / 2 - height / 2;
  const tiles = [];
  const n = 2 ** z;
  for (let x = Math.floor(left / TILE); x <= Math.floor((left + width) / TILE); x++) {
    for (let y = Math.max(0, Math.floor(top / TILE)); y <= Math.min(n - 1, Math.floor((top + height) / TILE)); y++) {
      tiles.push({ z, x: ((x % n) + n) % n, y, left: x * TILE - left, top: y * TILE - top });
    }
  }
  return { z, tiles, points: pts.map(([x, y]) => [Math.round((x - left) * 10) / 10, Math.round((y - top) * 10) / 10]) };
}

function draw(box, route, tilesUrl) {
  box.hidden = false; // shown first, so it has its width
  const width = Math.round(box.getBoundingClientRect().width) || 320;
  const { tiles, points } = layout(route, width);
  const src = (tile) => tilesUrl.replace("{z}", tile.z).replace("{x}", tile.x).replace("{y}", tile.y);
  const line = points.map((p) => p.join(",")).join(" ");
  const [sx, sy] = points[0];
  const [ex, ey] = points.at(-1);
  box.innerHTML = `${tiles.map((tile) => `<img class="act-map-tile" src="${esc(src(tile))}" alt="" loading="lazy" decoding="async" width="${TILE}" height="${TILE}" style="left:${tile.left}px;top:${tile.top}px">`).join("")}
    <svg class="act-map-route" viewBox="0 0 ${width} ${HEIGHT}" width="${width}" height="${HEIGHT}" aria-hidden="true" focusable="false">
      <polyline points="${line}" class="act-map-casing"/><polyline points="${line}" class="act-map-line"/>
      <circle cx="${sx}" cy="${sy}" r="4.5" class="act-map-start"/><circle cx="${ex}" cy="${ey}" r="4.5" class="act-map-end"/>
    </svg>
    <span class="act-map-credit">© OpenStreetMap</span>`;
}

async function fill(box, tilesUrl) {
  box.dataset.drawn = "1";
  let route = [];
  try {
    route = (await get("activity-route", { id: box.dataset.routeFor })).data.route || [];
  } catch {
    route = [];
  }
  if (!box.isConnected) return;
  if (route.length < 2) {
    box.remove();
    return;
  }
  draw(box, route, tilesUrl);
}

/** Fill every map box under `root` once it comes near the screen. Safe to call again after
 * more cards were added. */
export function mountRouteThumbs(root, tilesUrl) {
  const boxes = [...root.querySelectorAll("[data-route-for]:not([data-drawn]):not([data-watched])")];
  if (!boxes.length || !tilesUrl) return;
  if (typeof IntersectionObserver === "undefined") {
    for (const box of boxes) fill(box, tilesUrl);
    return;
  }
  // The box is hidden until it has a route, so the card it sits in is what is watched.
  const of = new Map();
  const watch = new IntersectionObserver((entries) => {
    for (const entry of entries) {
      if (!entry.isIntersecting) continue;
      watch.unobserve(entry.target);
      fill(of.get(entry.target), tilesUrl);
    }
  }, { rootMargin: "300px 0px" });
  for (const box of boxes) {
    box.dataset.watched = "1";
    const card = box.closest("li") || box.parentElement;
    of.set(card, box);
    watch.observe(card);
  }
}
