// The Route block of a planned run or ride in the item sheet (#315): the map with the hard
// blocks drawn thicker, one line about stops, length, climb and surface, the GPX, and behind
// "Another route" the shape, surface and start point. A new route applies at once, with Undo.
// Nothing is shown when no route router is set up or the session is not a run or ride outdoors.
import { get, meta, post, url } from "./api.js";
import { elevation, esc, km } from "./format.js";
import { N, t } from "./i18n.js";
import { cssToken, loadMapLibrary, mapStyle } from "./map_base.js";

const SHAPES = [["loop", N("Loop")], ["back", N("Out and back")]];
const SURFACES = [["any", N("Any surface")], ["paved", N("Paved")], ["unpaved", N("Unpaved")]];
const WISHES = [["flat", N("Flat")], ["near_water", N("Along the water")]];

// What the server can answer when there is no route.
N("the router found no route here");
N("the router has no map file for this area");
N("the router cannot be reached");
N("the length is not known: give a distance");

/** The one line that matters first: what the route means for the workout. */
export function stopsText(route) {
  const blocks = route.params?.hard_blocks_m || [];
  const inBlocks = route.params?.stops_in_blocks;
  const all = (route.signals_at_m || []).length;
  // Steps by time: where the blocks fall is an estimate, and the line says so.
  if (blocks.length && route.params.blocks_estimated) {
    if (inBlocks === 0) return t("Probably no traffic lights in your hard blocks.");
    return t("Probably traffic lights in your hard blocks ({n}). Another start point or out and back may avoid them.", { n: inBlocks });
  }
  if (blocks.length && inBlocks === 0) return t("No traffic lights in your hard blocks.");
  if (blocks.length && inBlocks === 1) return t("1 traffic light in your hard blocks. Another start point or out and back may avoid it.");
  if (blocks.length && inBlocks > 1) return t("{n} traffic lights in your hard blocks. Another start point or out and back may avoid them.", { n: inBlocks });
  if (all === 0) return t("No traffic lights on this route.");
  return all === 1 ? t("1 traffic light on this route.") : t("{n} traffic lights on this route.", { n: all });
}

/** Length, climb and surface; what the map does not know is said. */
export function factsText(route) {
  const s = route.surface || {};
  const share = (key, text) => (s[key] >= 0.05 ? t(text, { n: Math.round(s[key] * 100) }) : "");
  return [
    km(route.distance_m),
    t("{climb} climb", { climb: elevation(route.ascent_m) }),
    share("paved", N("{n}% paved")),
    share("unpaved", N("{n}% unpaved")),
    share("unknown", N("{n}% surface unknown")),
    route.params?.near_water ? t("{n}% along water", { n: Math.round((route.params.water_share || 0) * 100) }) : "",
  ].filter(Boolean).join(" · ");
}

/** The part of `line` ([lon, lat] points) from `start` to `end` metres along it. */
export function part(line, start, end) {
  const out = [];
  let at = 0;
  for (let i = 0; i < line.length; i++) {
    if (i > 0) {
      const [aLon, aLat] = line[i - 1];
      const [bLon, bLat] = line[i];
      const east = (bLon - aLon) * Math.cos((aLat * Math.PI) / 180);
      at += Math.hypot(east, bLat - aLat) * 111_195;
    }
    if (at >= start && at <= end) out.push(line[i]);
  }
  return out;
}

function choices(name, options, chosen) {
  return options.map(([value, label]) => `<label class="item-pick"><input type="radio" name="${name}" value="${esc(value)}"${value === chosen ? " checked" : ""}><span>${esc(label)}</span></label>`).join("");
}

function formHtml(state) {
  const { route, starts } = state;
  const asked = route?.params || {};
  const start = (starts.find((s) => s.name === route?.start) || starts[0]).id;
  return `<div data-route-form${route ? " hidden" : ""}>
    <fieldset class="item-row"><legend class="visually-hidden">${esc(t("Shape"))}</legend><span class="item-k" aria-hidden="true">${esc(t("Shape"))}</span><span class="item-picks">${choices("route-shape", SHAPES.map(([v, l]) => [v, t(l)]), asked.out_and_back ? "back" : "loop")}</span></fieldset>
    <fieldset class="item-row"><legend class="visually-hidden">${esc(t("Surface"))}</legend><span class="item-k" aria-hidden="true">${esc(t("Surface"))}</span><span class="item-picks">${choices("route-surface", SURFACES.map(([v, l]) => [v, t(l)]), asked.surface || "any")}</span></fieldset>
    <fieldset class="item-row"><legend class="visually-hidden">${esc(t("Preferably"))}</legend><span class="item-k" aria-hidden="true">${esc(t("Preferably"))}</span><span class="item-picks">${WISHES.map(([v, l]) => `<label class="item-pick"><input type="checkbox" name="route-prefer" value="${v}"${asked[v] ? " checked" : ""}><span>${esc(t(l))}</span></label>`).join("")}</span></fieldset>
    ${starts.length > 1 ? `<fieldset class="item-row"><legend class="visually-hidden">${esc(t("Start point"))}</legend><span class="item-k" aria-hidden="true">${esc(t("Start point"))}</span><span class="item-picks">${choices("route-start", starts.map((s) => [s.id, s.name]), start)}</span></fieldset>` : ""}
    <div class="item-row"><button class="btn" type="button" data-route-make>${esc(t("Make route"))}</button></div>
    <div class="item-row"><label class="item-k" for="route-wish">${esc(t("Or say it yourself"))}</label>
      <input id="route-wish" class="session-route-wish" autocomplete="off" placeholder="${esc(t("flat, and along the water"))}">
      <button class="btn" type="button" data-route-ask>${esc(t("Ask your AI coach"))}</button></div>
  </div>`;
}

function blockHtml(state, sessionId) {
  const { route, starts, can_suggest: can } = state;
  let body = "";
  if (route) {
    body = `<div class="session-route-map" data-route-map role="group" aria-label="${esc(t("Map of the route; your hard blocks are drawn thicker"))}"></div>
      <div class="session-route-text"><p><strong>${esc(stopsText(route))}</strong></p><p class="sub">${esc(factsText(route))}</p>
      <p class="actions"><a class="btn" href="${esc(url(`plan/session/${encodeURIComponent(sessionId)}/route.gpx`))}" download="route.gpx">${esc(t("Download GPX"))}</a>
      ${can && starts.length ? `<button class="btn" type="button" data-route-other aria-expanded="false">${esc(t("Another route"))}</button>` : ""}
      <button class="btn" type="button" data-route-remove>${esc(t("Remove route"))}</button></p></div>`;
  }
  if (can && !starts.length) {
    body += `<div class="item-row"><span>${esc(t("Add a start point first."))} <a href="#/zones">${esc(t("Start points"))}</a></span></div>`;
  } else if (can) {
    body += formHtml(state);
  }
  return `<div class="item-row"><h3 class="item-k session-route-title" id="session-route-title">${esc(t("Route"))}</h3></div>${body}
    <p class="session-route-status sub" role="status" data-route-status></p>`;
}

function drawMap(maplibregl, el, route, tiles) {
  const line = route.line;
  const lons = line.map((p) => p[0]);
  const lats = line.map((p) => p[1]);
  const map = new maplibregl.Map({
    container: el,
    style: mapStyle(tiles),
    bounds: [[Math.min(...lons), Math.min(...lats)], [Math.max(...lons), Math.max(...lats)]],
    fitBoundsOptions: { padding: 24 },
    attributionControl: { compact: true },
  });
  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
  map.scrollZoom.disable(); // the sheet scrolls; zoom with the buttons, pinch or double-click
  map.on("load", () => {
    const feature = (coordinates) => ({ type: "Feature", properties: {}, geometry: { type: "LineString", coordinates } });
    const add = (id, features, color, width) => {
      map.addSource(id, { type: "geojson", data: { type: "FeatureCollection", features } });
      map.addLayer({ id, type: "line", source: id, paint: { "line-color": color, "line-width": width }, layout: { "line-cap": "round", "line-join": "round" } });
    };
    const blocks = (route.params?.hard_blocks_m || []).map(([from, to]) => part(line, from, to)).filter((p) => p.length > 1);
    add("route-casing", [feature(line)], cssToken("surface"), 6);
    add("route-blocks", blocks.map(feature), cssToken("s1"), 8);
    add("route-line", [feature(line)], cssToken("s1"), 3);
    map.addSource("route-start", { type: "geojson", data: { type: "Feature", properties: {}, geometry: { type: "Point", coordinates: line[0] } } });
    map.addLayer({ id: "route-start", type: "circle", source: "route-start", paint: { "circle-radius": 6, "circle-color": cssToken("msg-success"), "circle-stroke-color": cssToken("surface"), "circle-stroke-width": 2 } });
  });
  return map;
}

/**
 * Fill `el` with the route of planned session `sessionId`; returns what frees the map.
 * `ask(wish)` takes the athlete's own words to the AI coach's chat.
 */
export function mountSessionRoute(el, sessionId, ask) {
  const id = encodeURIComponent(sessionId);
  let map = null;
  let gone = false;
  const free = () => {
    map?.remove();
    map = null;
  };
  const draw = (state, message = "", undo = false) => {
    free();
    el.hidden = !state.available && !message; // after a removal the Undo stays
    if (el.hidden) return;
    el.innerHTML = blockHtml(state, sessionId);
    const status = el.querySelector("[data-route-status]");
    status.innerHTML = message ? `${esc(message)}${undo ? ` <button class="btn small" type="button" data-route-undo>${esc(t("Undo"))}</button>` : ""}` : "";
    const box = el.querySelector("[data-route-map]");
    if (!box) return;
    if (!state.route.line.length) {
      box.remove();
      return;
    }
    Promise.all([loadMapLibrary(), meta()]).then(
      ([maplibregl, m]) => {
        if (!gone && box.isConnected) map = drawMap(maplibregl, box, state.route, m.data.tiles);
      },
      () => box.remove(), // no map rather than an empty box
    );
  };
  const act = async (button, call, message, undo) => {
    const status = el.querySelector("[data-route-status]");
    button.disabled = true;
    if (button.matches("[data-route-make]")) status.textContent = t("Looking for a route in four directions…");
    try {
      const { data } = await call();
      if (gone) return;
      draw(data, message, undo);
      el.querySelector("[data-route-undo], [data-route-other], [data-route-make]")?.focus();
    } catch (error) {
      if (gone) return;
      button.disabled = false;
      status.textContent = t("No route: {error}", { error: t(error.message) });
    }
  };
  const chosen = (name) => el.querySelector(`[name="${name}"]:checked`)?.value;
  const onClick = (event) => {
    const button = event.target.closest("button");
    if (!button) return;
    if (button.matches("[data-route-other]")) {
      const form = el.querySelector("[data-route-form]");
      form.hidden = !form.hidden;
      button.setAttribute("aria-expanded", String(!form.hidden));
      if (!form.hidden) form.querySelector("input:checked").focus();
    } else if (button.matches("[data-route-make]")) {
      const had = Boolean(el.querySelector("[data-route-map], [data-route-other]"));
      const body = { out_and_back: chosen("route-shape") === "back", surface: chosen("route-surface"), start_id: chosen("route-start") || null };
      for (const [wish] of WISHES) body[wish] = Boolean(el.querySelector(`[name="route-prefer"][value="${wish}"]`).checked);
      act(button, () => post(`plan/session/${id}/route`, body), t("New route set."), had);
    } else if (button.matches("[data-route-ask]")) {
      const field = el.querySelector("#route-wish");
      if (field.value.trim()) ask(field.value.trim());
      else field.focus();
    } else if (button.matches("[data-route-remove]")) {
      act(button, () => post(`plan/session/${id}/route/delete`), t("Route removed."), true);
    } else if (button.matches("[data-route-undo]")) {
      act(button, () => post(`plan/session/${id}/route/undo`), t("Undone."), false);
    }
  };
  el.addEventListener("click", onClick);
  el.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" || event.target.id !== "route-wish") return;
    event.preventDefault(); // Enter asks; it does not save the sheet
    el.querySelector("[data-route-ask]").click();
  });
  // The choices are no edit of the session: the sheet's own form does not see them.
  el.addEventListener("change", (event) => event.stopPropagation());
  get(`plan/session/${id}/route`).then(({ data }) => { if (!gone) draw(data); }, () => { el.hidden = true; });
  return () => {
    gone = true;
    free();
  };
}
