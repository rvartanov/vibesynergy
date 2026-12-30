// The Route block of a planned run or ride in the item sheet (#315), and of a route without a
// workout on the Routes page (#1000, `state.own`): the map with the hard
// blocks drawn thicker, one line about stops, length, climb and surface, the GPX, and behind
// "Another route" the shape, surface, start point and a place to pass. A new route applies at once, with Undo.
// Nothing is shown when no route router is set up or the session is not a run or ride outdoors.
import { get, meta, post, url } from "./api.js";
import { elevation, esc, fromInput, inputQuestion, inputText, inputUnit, km, longDate } from "./format.js";
import { N, t } from "./i18n.js";
import { cssToken, focusMap, loadMapLibrary, mapStyle, pickMap } from "./map_base.js";
import { windText } from "./weather_units.js";

const SHAPES = [["loop", N("Loop")], ["back", N("Out and back")]];
const SURFACES = [["any", N("Any surface")], ["paved", N("Paved")], ["unpaved", N("Unpaved")]];
const HILLS = [["any", N("Any climb")], ["flat", N("Flat")], ["hilly", N("Hilly")]];
const WISHES = [["near_water", N("Along the water")]];

// What the server can answer when there is no route.
N("the router found no route here");
N("the router has no map file for this area");
N("the router cannot be reached");
N("the length is not known: give a distance");
N("the place is too far away for this length");
N("the router found no route past this place");
N("this route is not there any more");
N("this route is for another sport");
N("Garmin is not connected");
N("Garmin did not answer as expected; try again later");
N("Garmin did not delete the route; try again later");
N("Garmin did not keep the route private, so it was taken off again");
N("Garmin did not keep the route private and did not delete it; take it off later");

function stopParts(lights, crossings) {
  const a = lights && (lights === 1 ? t("1 traffic light") : t("{n} traffic lights", { n: lights }));
  const b = crossings && (crossings === 1 ? t("1 busy road to cross") : t("{n} busy roads to cross", { n: crossings }));
  return a && b ? t("{a} and {b}", { a, b }) : a || b || "";
}

/** The one line that matters first: what the route means for the workout. */
export function stopsText(route) {
  const asked = route.params || {};
  const knows = Array.isArray(asked.crossings_at_m); // a route from before crossings were counted
  if ((asked.hard_blocks_m || []).length) {
    const what = stopParts(asked.stops_in_blocks, asked.crossings_in_blocks);
    // Steps by time: where the blocks fall is an estimate, and the line says so.
    if (what) {
      return asked.blocks_estimated
        ? t("Probably in your hard blocks: {what}. Another start point or out and back may help.", { what })
        : t("In your hard blocks: {what}. Another start point or out and back may help.", { what });
    }
    if (!knows) return asked.blocks_estimated ? t("Probably no traffic lights in your hard blocks.") : t("No traffic lights in your hard blocks.");
    return asked.blocks_estimated ? t("Probably no traffic lights or busy roads to cross in your hard blocks.") : t("No traffic lights or busy roads to cross in your hard blocks.");
  }
  const what = stopParts((route.signals_at_m || []).length, (asked.crossings_at_m || []).length);
  if (what) return t("On this route: {what}.", { what });
  return knows ? t("No traffic lights or busy roads to cross on this route.") : t("No traffic lights on this route.");
}

/** The wind of the day on the route, or "" when there is nothing to tell. */
export function windLine(wind) {
  if (!wind) return "";
  const speed = windText(wind.wind_ms);
  if (wind.blocks === "against") return t("Expect headwind in your hard blocks (up to {speed}).", { speed });
  if (wind.blocks === "behind") return t("Expect tailwind in your hard blocks (up to {speed}).", { speed });
  if (wind.blocks) return t("Expect wind from changing sides in your hard blocks (up to {speed}).", { speed });
  if (wind.out === "against" && wind.back === "behind") return t("Expect headwind on the way out and tailwind on the way back (up to {speed}).", { speed });
  if (wind.out === "behind" && wind.back === "against") return t("Expect tailwind on the way out and headwind on the way back (up to {speed}).", { speed });
  return t("Expect wind from changing sides (up to {speed}).", { speed });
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
    route.params?.via ? t("past {name}", { name: route.params.via }) : "",
    route.params?.via_on_map ? t("past the place you tapped") : "",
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

/** One line about a route in a list: the day of its workout, the length and the climb. */
export function routeFacts(row) {
  return [row.date ? longDate(row.date) : "", km(row.distance_m), t("{climb} climb", { climb: elevation(row.ascent_m) })].filter(Boolean).join(" · ");
}

function choices(name, options, chosen) {
  return options.map(([value, label]) => `<label class="item-pick"><input type="radio" name="${name}" value="${esc(value)}"${value === chosen ? " checked" : ""}><span>${esc(label)}</span></label>`).join("");
}

/** Where the route is on Garmin: one line with what can be done about it. */
function garminHtml({ route, garmin, own }) {
  if (!garmin) return "";
  const why = route && garmin.why ? `<p id="route-garmin-why">${esc(garmin.why === "skipped" ? t("This workout is skipped, so its route does not go to Garmin. Put the workout back and it goes again.") : t("This route was made for another sport, so it does not go to Garmin. Make another route for this workout."))}</p>` : "";
  const send = (label) => `<button class="btn small" type="button" data-route-send${why ? ' disabled aria-describedby="route-garmin-why"' : ""}>${esc(t(label))}</button>`;
  if (garmin.not_private) {
    return `<div class="session-route-text" data-route-garmin><p class="notice error" role="alert">${esc(t("Garmin did not keep this route private and has not deleted it yet. VibeSynergy keeps trying. To be sure, delete “{name}” in Garmin Connect under Courses.", { name: garmin.name }))}</p>
      ${garmin.connected ? `<p class="actions"><button class="btn small" type="button" data-route-unsend>${esc(t("Take off Garmin"))}</button></p>` : ""}</div>`;
  }
  if (garmin.pending && !(garmin.sent === "this" && garmin.queued)) {
    return `<div class="session-route-text" data-route-garmin><p role="status">${esc(route && !why ? t("On its way to Garmin. Sync your watch in a few minutes to get it.") : t("Being taken off Garmin."))}</p></div>`;
  }
  if (!garmin.sent) {
    return route && garmin.connected ? `<div class="session-route-text" data-route-garmin>${why || `<p>${esc(t("Not on Garmin."))}</p>`}<p class="actions">${send("Send to Garmin")}</p></div>` : "";
  }
  const where = garmin.sent === "earlier"
    ? own ? t("Garmin still has the earlier version of this route.") : t("Garmin still has an earlier route of this workout.")
    : garmin.queued
      ? t("On Garmin as “{name}”. Sync your watch, then find it there under Courses.", { name: garmin.name })
      : t("On Garmin as “{name}”, but not on its way to your watch yet.", { name: garmin.name });
  return `<div class="session-route-text" data-route-garmin><p role="status">${esc(where)}</p>${why}
    <p class="actions">${garmin.connected && route ? send(garmin.sent === "this" ? N("Send again") : N("Send to Garmin")) : ""}
    ${garmin.connected ? `<button class="btn small" type="button" data-route-unsend>${esc(t("Take off Garmin"))}</button>` : ""}</p></div>`;
}

function formHtml(state, spot, distance, asks) {
  const { route, starts, own } = state;
  const from = route || state.last;
  const asked = from?.params || {};
  const start = (starts.find((s) => s.name === from?.start) || starts[0]).id;
  const saved = starts.length > 1 ? starts.map((s) => [s.id, s.name]) : []; // the only one is the start
  const via = (asked.via_on_map && spot && "map") || saved.find(([, name]) => name === asked.via)?.[0] || "any";
  return `<div data-route-form${route ? " hidden" : ""}>
    ${own ? `<div class="item-row"><label class="item-k" for="route-length">${esc(t("Length ({unit})", { unit: inputUnit("distance") }))}</label><input id="route-length" class="session-route-length" inputmode="decimal" autocomplete="off" value="${esc(inputText("distance", (route ? asked.target_m : distance) || null))}"></div>` : ""}
    <fieldset class="item-row"><legend class="visually-hidden">${esc(t("Shape"))}</legend><span class="item-k" aria-hidden="true">${esc(t("Shape"))}</span><span class="item-picks">${choices("route-shape", SHAPES.map(([v, l]) => [v, t(l)]), asked.out_and_back ? "back" : "loop")}</span></fieldset>
    <fieldset class="item-row"><legend class="visually-hidden">${esc(t("Surface"))}</legend><span class="item-k" aria-hidden="true">${esc(t("Surface"))}</span><span class="item-picks">${choices("route-surface", SURFACES.map(([v, l]) => [v, t(l)]), asked.surface || "any")}</span></fieldset>
    <fieldset class="item-row"><legend class="visually-hidden">${esc(t("Climb"))}</legend><span class="item-k" aria-hidden="true">${esc(t("Climb"))}</span><span class="item-picks">${choices("route-hills", HILLS.map(([v, l]) => [v, t(l)]), asked.hills || (asked.flat ? "flat" : "any"))}</span></fieldset>
    <fieldset class="item-row"><legend class="visually-hidden">${esc(t("Preferably"))}</legend><span class="item-k" aria-hidden="true">${esc(t("Preferably"))}</span><span class="item-picks">${WISHES.map(([v, l]) => `<label class="item-pick"><input type="checkbox" name="route-prefer" value="${v}"${asked[v] ? " checked" : ""}><span>${esc(t(l))}</span></label>`).join("")}</span></fieldset>
    ${starts.length > 1 ? `<fieldset class="item-row"><legend class="visually-hidden">${esc(t("Start point"))}</legend><span class="item-k" aria-hidden="true">${esc(t("Start point"))}</span><span class="item-picks">${choices("route-start", starts.map((s) => [s.id, s.name]), start)}</span></fieldset>` : ""}
    <fieldset class="item-row"><legend class="visually-hidden">${esc(t("Past"))}</legend><span class="item-k" aria-hidden="true">${esc(t("Past"))}</span><span class="item-picks">${choices("route-via", [["any", t("Anywhere")], ...saved, ["map", t("Choose on the map")]], via)}</span></fieldset>
    <div data-route-spot hidden><p class="session-route-text sub" id="route-spot-hint">${esc(t("Tap the place on the map, or move the map with the arrow keys and press Enter for its centre."))}</p>
      <div class="session-route-map route-start-map" data-route-spot-map tabindex="0" role="application" aria-label="${esc(t("Map to choose the place"))}" aria-describedby="route-spot-hint"></div>
      <p class="session-route-status sub" role="status" data-route-spot-status></p></div>
    <div class="item-row"><button class="btn" type="button" data-route-make>${esc(t("Make route"))}</button></div>
    ${!asks ? "" : `<div class="item-row"><label class="item-k" for="route-wish">${esc(t("Or say it yourself"))}</label>
      <input id="route-wish" class="session-route-wish" autocomplete="off" placeholder="${esc(t("flat, and along the water"))}">
      <button class="btn" type="button" data-route-ask>${esc(t("Ask your AI coach"))}</button></div>`}
  </div>`;
}

function blockHtml(state, sessionId, spot, distance, asks) {
  const { route, starts, garmin, own, can_suggest: can } = state;
  const pick = can && !own ? `<button class="btn" type="button" data-route-pick aria-expanded="false">${esc(t("Choose one of my routes"))}</button>` : "";
  let body = "";
  if (route) {
    body = `<div class="session-route-map" data-route-map role="group" aria-label="${esc(t("Map of the route; your hard blocks are drawn thicker"))}"></div>
      <div class="session-route-text"><p><strong>${esc(stopsText(route))}</strong></p><p class="sub">${esc(factsText(route))}</p><p class="sub" data-route-wind hidden></p>
      <p class="actions"><a class="btn" href="${esc(url(`plan/session/${encodeURIComponent(sessionId)}/route.gpx`))}" download="route.gpx">${esc(t("Download GPX"))}</a>
      ${can && starts.length ? `<button class="btn" type="button" data-route-other aria-expanded="false">${esc(t("Another route"))}</button>` : ""}
      ${pick}${own ? "" : `<button class="btn" type="button" data-route-remove>${esc(t("Remove route"))}</button>`}</p>
      <details class="details" name="session-route" data-route-watch><summary>${esc(t("Route on your watch"))}</summary><p class="sub">${esc(garmin?.connected && own ? t("Send to Garmin puts the route in your own Garmin account as a private course, with the place where it starts. After a sync it is on your watch under Courses.") : garmin?.connected ? t("The route goes to your own Garmin account as a private course, with the place where it starts. After a sync it is on your watch under Courses. Choose the course there first, then your workout, and only then press start.") : t("The route does not go to your watch by itself. Download the GPX, open it on your phone with Garmin Connect and send the course to your watch there. On the Garmin Connect website you import it under Courses."))}</p>${garmin?.connected && !own ? `<label class="check"><input type="checkbox" data-route-by-itself${garmin.by_itself ? " checked" : ""}> ${esc(t("Send my routes to Garmin by itself"))}</label>` : ""}</details></div>`;
  }
  body += `<div data-route-garmin-box>${garminHtml(state)}</div>`;
  if (pick) body += `${route ? "" : `<div class="item-row">${pick}</div>`}<div data-route-picks hidden></div>`;
  if (can && !starts.length) {
    body += `<div class="item-row"><span>${esc(t("Add a place to start from first."))} <a href="#/routes">${esc(t("Places"))}</a></span></div>`;
  } else if (can) {
    body += formHtml(state, spot, distance, asks);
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
 * `ask(wish)` takes the athlete's own words to the AI coach's chat. For an own route without a
 * workout: `distance` (metres) to start with, and `onRoute` when it got a route.
 */
export function mountSessionRoute(el, sessionId, ask, { distance = null, onRoute = null } = {}) {
  const id = encodeURIComponent(sessionId);
  let map = null;
  let gone = false;
  let spot = null; // tapped on the map for this once; it stays on this screen
  let spotMap = null;
  let spotMapOpens = 0;
  let family = null;
  let names = new Map(); // of the saved places, by id
  const free = () => {
    map?.remove();
    spotMap?.remove();
    map = spotMap = null;
    spotMapOpens += 1;
  };
  const status = (text) => { el.querySelector("[data-route-status]").textContent = text; };
  const hint = (text) => { el.querySelector("[data-route-spot-status]").textContent = text; }; // the Undo stays
  // The start's own place cannot be passed too; the map to tap on shows when it is asked for.
  const showVia = async () => {
    const form = el.querySelector("[data-route-form]");
    if (!form) return;
    const start = chosen("route-start");
    for (const input of form.querySelectorAll('[name="route-via"]')) {
      input.disabled = input.value === start;
      const saved = names.get(input.value);
      if (saved) input.nextElementSibling.textContent = input.disabled ? t("{name} (start)", { name: saved }) : saved;
      if (input.disabled && input.checked) form.querySelector('[name="route-via"][value="any"]').checked = true;
    }
    const box = form.querySelector("[data-route-spot]");
    box.hidden = chosen("route-via") !== "map";
    if (box.hidden || form.hidden || box.dataset.ready) return;
    box.dataset.ready = "1";
    const opens = spotMapOpens;
    const over = () => gone || opens !== spotMapOpens;
    try {
      const { data } = await get("route-starts");
      const from = data.starts.find((s) => s.id === start) || data.starts[0];
      const made = await pickMap(form.querySelector("[data-route-spot-map]"), {
        from: spot || from,
        zoom: 12,
        chosen: spot,
        gone: over,
        onPick: (at) => {
          spot = at;
          hint(t("Place chosen on the map."));
        },
      });
      if (made) spotMap = made;
    } catch {
      if (over()) return;
      delete box.dataset.ready;
      hint(t("The map does not load. Try again."));
    }
  };
  // While a route is on its way only its line changes: a choice in the form stays as it is.
  let asking = 0;
  let shown = {};
  let asked = 0; // an answer from before the last tap is old
  const follow = ({ garmin }) => {
    clearTimeout(asking);
    const mine = ++asked;
    shown = { garmin };
    if (gone || !garmin?.pending) return;
    asking = setTimeout(() => {
      get(`plan/session/${id}/route`).then(({ data }) => {
        const box = el.querySelector("[data-route-garmin-box]");
        if (gone || mine !== asked || !box) return;
        const html = garminHtml(data);
        if (box.innerHTML !== html) box.innerHTML = html;
        follow(data);
      }, () => {});
    }, 5000);
  };
  const draw = (state, message = "", undo = false) => {
    free();
    follow(state);
    el.hidden = !state.available && !message; // after a removal the Undo stays
    if (el.hidden) return;
    el.innerHTML = blockHtml(state, sessionId, spot, distance, Boolean(ask));
    family = state.family;
    names = new Map(state.starts.map((s) => [s.id, s.name]));
    showVia();
    el.querySelector("[data-route-status]").innerHTML = message ? `${esc(message)}${undo ? ` <button class="btn small" type="button" data-route-undo>${esc(t("Undo"))}</button>` : ""}` : "";
    const windBox = el.querySelector("[data-route-wind]");
    if (windBox) {
      get(`plan/session/${id}/route/wind`).then(({ data }) => {
        windBox.textContent = windLine(data.wind);
        windBox.hidden = !data.wind;
      }, () => {}); // no forecast: no line
    }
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
    button.disabled = true;
    clearTimeout(asking);
    asked += 1;
    if (button.matches("[data-route-send], [data-route-unsend]")) status(t("Asking Garmin…"));
    if (button.matches("[data-route-make]")) status(chosen("route-via") === "any" ? t("Looking for a route in four directions…") : t("Looking for a route past this place…"));
    try {
      const { data } = await call();
      if (gone) return;
      draw(data, message, undo);
      if (data.route) onRoute?.(data);
      el.querySelector("[data-route-undo], [data-route-other], [data-route-make]")?.focus();
    } catch (error) {
      if (gone) return;
      button.disabled = false;
      follow(shown);
      const garmin = button.matches("[data-route-send], [data-route-unsend]");
      status(garmin ? t("Not done: {error}", { error: t(error.message) }) : t("No route: {error}", { error: t(error.message) }));
    }
  };
  /** The athlete's other routes in this sport, to take one of them. */
  const pickRoute = async (button) => {
    const box = el.querySelector("[data-route-picks]");
    box.hidden = !box.hidden;
    button.setAttribute("aria-expanded", String(!box.hidden));
    if (box.hidden) return;
    const { data } = await get("routes");
    if (gone || !box.isConnected) return;
    const mine = data.routes.filter((r) => r.family === family && r.id !== sessionId);
    box.innerHTML = mine.length
      ? `<ul class="route-start-list">${mine.map((r) => `<li class="route-start"><span class="route-start-name"><strong>${esc(r.name)}</strong> <span class="sub">${esc(routeFacts(r))}</span></span><button class="btn small" type="button" data-route-use="${esc(r.id)}" aria-label="${esc(t("Use {name}", { name: r.name }))}">${esc(t("Use"))}</button></li>`).join("")}</ul>`
      : `<p class="session-route-text sub">${esc(t("You have no other routes for this sport yet."))}</p>`;
    box.querySelector("button")?.focus();
  };
  const chosen = (name) => el.querySelector(`[name="${name}"]:checked`)?.value;
  const onClick = (event) => {
    const button = event.target.closest("button");
    if (!button) return;
    if (button.matches("[data-route-other]")) {
      const form = el.querySelector("[data-route-form]");
      form.hidden = !form.hidden;
      button.setAttribute("aria-expanded", String(!form.hidden));
      if (!form.hidden) {
        form.querySelector("input:checked").focus();
        showVia();
      }
    } else if (button.matches("[data-route-pick]")) {
      pickRoute(button).catch((error) => status(t("Could not load: {error}", { error: error.message })));
    } else if (button.matches("[data-route-use]")) {
      const had = Boolean(el.querySelector("[data-route-map], [data-route-other]"));
      act(button, () => post(`plan/session/${id}/route/use`, { source_id: button.dataset.routeUse }), t("New route set."), had);
    } else if (button.matches("[data-route-make]")) {
      const had = Boolean(el.querySelector("[data-route-map], [data-route-other]"));
      const via = chosen("route-via");
      if (via === "map" && !spot) {
        hint(t("Choose the place on the map first."));
        focusMap(el.querySelector("[data-route-spot-map]"));
        return;
      }
      const body = { out_and_back: chosen("route-shape") === "back", surface: chosen("route-surface"), hills: chosen("route-hills"), start_id: chosen("route-start") || null, via_id: via === "any" || via === "map" ? null : via, via: via === "map" ? spot : null };
      const length = el.querySelector("#route-length");
      if (length) {
        const typed = fromInput("distance", length.value);
        if (!(typed > 0)) {
          status(inputQuestion("distance", length.value) || t("Fill in the length."));
          length.focus();
          return;
        }
        body.distance_m = typed;
      }
      for (const [wish] of WISHES) body[wish] = Boolean(el.querySelector(`[name="route-prefer"][value="${wish}"]`).checked);
      act(button, () => post(`plan/session/${id}/route`, body), t("New route set."), had);
    } else if (button.matches("[data-route-ask]")) {
      const field = el.querySelector("#route-wish");
      if (field.value.trim()) ask(field.value.trim());
      else field.focus();
    } else if (button.matches("[data-route-remove]")) {
      act(button, () => post(`plan/session/${id}/route/delete`), t("Route removed."), true);
    } else if (button.matches("[data-route-send]")) {
      act(button, () => post(`plan/session/${id}/route/garmin`), t("Sent to Garmin. Sync your watch to get it."), false);
    } else if (button.matches("[data-route-unsend]")) {
      act(button, () => post(`plan/session/${id}/route/garmin/delete`), t("Taken off Garmin Connect."), false);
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
  el.addEventListener("change", (event) => {
    event.stopPropagation();
    if (event.target.matches("[data-route-by-itself]")) {
      const box = event.target;
      post("prefs", { changes: { garmin_routes: box.checked } }).then(() => status(t("Saved.")), (error) => {
        box.checked = !box.checked;
        status(t("Not done: {error}", { error: t(error.message) }));
      });
    }
    if (["route-via", "route-start"].includes(event.target.name)) showVia();
  });
  get(`plan/session/${id}/route`).then(({ data }) => { if (!gone) draw(data); }, () => { el.hidden = true; });
  return () => {
    gone = true;
    clearTimeout(asking);
    free();
  };
}
