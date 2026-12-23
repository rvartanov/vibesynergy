// Training → Zones & thresholds → Start points (#315): the places a route starts from, each
// with a name, one of them the default. A new one is a point on the map: look up a place or
// use this device's location, tap the exact spot, name it and Save. The place stays in this
// app; an AI coach sees the name only.
import { get, meta, post } from "./api.js";
import { esc } from "./format.js";
import { N, language, t } from "./i18n.js";
import { cssToken, loadMapLibrary, mapStyle } from "./map_base.js";

N("there is a start point with this name already");

function rowHtml(start) {
  return `<li class="route-start"><span class="route-start-name"><strong>${esc(start.name)}</strong>${start.default ? ` <span class="sub">${esc(t("default"))}</span>` : ""}</span>
    ${start.default ? "" : `<button class="btn small" type="button" data-start-default="${esc(start.id)}" aria-label="${esc(t("Make {name} the default", { name: start.name }))}">${esc(t("Make default"))}</button>`}
    <button class="btn small" type="button" data-start-edit="${esc(start.id)}" aria-label="${esc(t("Change {name}", { name: start.name }))}">${esc(t("Change"))}</button>
    <button class="btn small" type="button" data-start-delete="${esc(start.id)}" aria-label="${esc(t("Delete {name}", { name: start.name }))}">${esc(t("Delete"))}</button></li>`;
}

function formHtml(start) {
  return `<form class="route-start-form" data-start-form novalidate>
    <h3>${esc(start ? t("Change {name}", { name: start.name }) : t("New start point"))}</h3>
    <div class="settings-field"><label for="route-start-find">${esc(t("Look up a place"))}</label>
      <div class="settings-save"><input class="btn" id="route-start-find" type="search" autocomplete="off">
        <button class="btn" type="button" data-start-find>${esc(t("Search"))}</button>
        <button class="btn" type="button" data-start-here>${esc(t("Use my location"))}</button></div>
      <ul class="trends" data-start-found></ul></div>
    <p class="sub" id="route-start-hint">${esc(t("Tap the map where you start, or move the map with the arrow keys and press Enter for its centre."))}</p>
    <div class="route-start-map" data-start-map tabindex="0" role="application" aria-label="${esc(t("Map to choose the start point"))}" aria-describedby="route-start-hint"></div>
    <div class="settings-field"><label for="route-start-name">${esc(t("Name"))}</label>
      <input class="btn" id="route-start-name" name="name" maxlength="60" autocomplete="off" value="${esc(start?.name || "")}"></div>
    <p class="actions"><button class="btn primary" type="submit">${esc(t("Save"))}</button>
      <button class="btn" type="button" data-start-cancel>${esc(t("Cancel"))}</button></p>
  </form>`;
}

/** Fill `el` with the card; it stays empty while no route router is set up. */
export async function routeStarts(el, { stale }) {
  const { data } = await get("route-starts");
  if (stale()) return;
  if (!data.on && !data.starts.length) {
    el.hidden = true;
    return;
  }
  el.hidden = false;
  el.setAttribute("aria-labelledby", "route-starts-title");
  let starts = data.starts;
  let place = null;
  let map = null;
  let marker = null;
  let editing = null;

  const say = (html) => { el.querySelector("[data-start-status]").innerHTML = html; };
  const closeForm = () => {
    map?.remove();
    map = marker = place = editing = null;
    el.querySelector("[data-start-slot]").innerHTML = "";
    el.querySelector("[data-start-add]").hidden = false;
  };
  const list = () => {
    el.querySelector("[data-start-list]").innerHTML = starts.map(rowHtml).join("");
  };
  // A place where many workouts start and that is not in the list: a quiet line, never a must.
  let suggested = null;
  const suggest = async () => {
    suggested = data.on ? (await get("route-starts/suggested")).data.suggested : null;
    const line = el.querySelector("[data-start-suggested]");
    if (stale() || !line) return;
    line.hidden = !suggested;
    line.innerHTML = suggested ? `${esc(t("You often start at a place that is not in this list ({n} times in 3 months).", { n: suggested.times }))} <button class="btn small" type="button" data-start-suggest>${esc(t("Show and add"))}</button>` : "";
  };
  const reload = async () => {
    starts = (await get("route-starts")).data.starts;
    if (stale()) return;
    list();
    suggest().catch(() => {});
  };

  el.innerHTML = `<h2 id="route-starts-title">${esc(t("Start points"))}</h2>
    <p class="sub">${esc(t("Where your routes start. Your AI coach only sees the name, not the place."))}</p>
    <ul class="route-start-list" data-start-list></ul>
    <p data-start-suggested hidden></p>
    <p data-start-status role="status" aria-live="polite"></p>
    <button class="btn" type="button" data-start-add>${esc(t("Add start point"))}</button>
    <div data-start-slot></div>`;
  list();
  suggest().catch(() => {}); // only a help: without it the card works the same

  const pick = (lngLat, maplibregl) => {
    place = { latitude: lngLat.lat, longitude: lngLat.lng };
    marker ??= new maplibregl.Marker({ color: cssToken("action") });
    marker.setLngLat(lngLat).addTo(map);
    say(esc(t("Start point chosen on the map.")));
  };
  const openForm = async (start, at = null) => {
    if (map) closeForm();
    editing = start;
    say("");
    el.querySelector("[data-start-add]").hidden = true;
    el.querySelector("[data-start-slot]").innerHTML = formHtml(start);
    el.querySelector(at ? "#route-start-name" : "#route-start-find").focus();
    const box = el.querySelector("[data-start-map]");
    const [maplibregl, m] = await Promise.all([loadMapLibrary(), meta()]);
    if (stale() || !box.isConnected) return;
    const from = start || at || starts[0];
    map = new maplibregl.Map({
      container: box,
      style: mapStyle(m.data.tiles),
      center: from ? [from.longitude, from.latitude] : [5, 50],
      zoom: from ? 14 : 4,
      attributionControl: { compact: true },
    });
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    if (start || at) pick(map.getCenter(), maplibregl);
    map.on("click", (event) => pick(event.lngLat, maplibregl));
    box.addEventListener("keydown", (event) => {
      if (event.key !== "Enter" || event.target.closest("button, a, summary")) return;
      event.preventDefault();
      pick(map.getCenter(), maplibregl);
    });
  };
  const show = (longitude, latitude, zoom) => map?.jumpTo({ center: [longitude, latitude], zoom });
  const find = async () => {
    const q = el.querySelector("#route-start-find").value.trim();
    if (q.length < 2) return say(esc(t("Type at least two letters.")));
    const { data: reply } = await get("weather/places", { q, lang: language() === "en" ? "en" : "nl" });
    const box = el.querySelector("[data-start-found]");
    if (stale() || !box) return undefined;
    const found = reply.places || [];
    box.innerHTML = found.map((p, i) => `<li><button class="btn" type="button" data-start-show="${i}">${esc(p.name)}</button>${p.where ? ` <span class="sub">${esc(p.where)}</span>` : ""}</li>`).join("");
    for (const button of box.querySelectorAll("[data-start-show]")) {
      button.addEventListener("click", () => {
        const p = found[Number(button.dataset.startShow)];
        show(p.longitude, p.latitude, 13);
        box.innerHTML = "";
        el.querySelector("[data-start-map]").focus();
      });
    }
    return say(esc(found.length ? t("{n} places found. Choose one.", { n: found.length }) : t("No place found. Try another spelling.")));
  };
  const here = () => {
    if (!navigator.geolocation) return say(esc(t("This device gives no location. Look up a place instead.")));
    say(esc(t("Looking up your location…")));
    return navigator.geolocation.getCurrentPosition(
      ({ coords }) => {
        show(coords.longitude, coords.latitude, 16);
        say(esc(t("Tap the exact spot on the map.")));
      },
      () => say(esc(t("This device gives no location. Look up a place instead."))),
      { enableHighAccuracy: true, timeout: 15_000 },
    );
  };

  const failed = (error) => say(esc(t("Not saved: {error}", { error: t(error.message) })));
  el.addEventListener("click", (event) => {
    const button = event.target.closest("button");
    if (!button) return;
    const id = button.dataset.startDefault || button.dataset.startEdit || button.dataset.startDelete || button.dataset.startRestore;
    const start = starts.find((s) => s.id === id);
    if (button.matches("[data-start-add]")) openForm(null).catch(failed);
    else if (button.matches("[data-start-suggest]")) openForm(null, suggested).catch(failed);
    else if (button.matches("[data-start-edit]")) openForm(start).catch(failed);
    else if (button.matches("[data-start-cancel]")) {
      closeForm();
      say("");
      el.querySelector("[data-start-add]").focus();
    } else if (button.matches("[data-start-find]")) find().catch((error) => say(esc(error.message)));
    else if (button.matches("[data-start-here]")) here();
    else if (button.matches("[data-start-default]")) {
      post(`route-starts/${id}`, { default: true }).then(reload).then(() => say(esc(t("Saved.")))).catch(failed);
    } else if (button.matches("[data-start-delete]")) {
      if (editing?.id === id) closeForm();
      post(`route-starts/${id}/delete`).then(reload).then(() => {
        say(`${esc(t("Deleted: {name}.", { name: start.name }))} <button class="btn small" type="button" data-start-restore="${esc(id)}">${esc(t("Undo"))}</button>`);
        el.querySelector("[data-start-restore]").focus();
      }).catch(failed);
    } else if (button.matches("[data-start-restore]")) {
      post(`route-starts/${id}/restore`).then(reload).then(() => say(esc(t("Undone.")))).catch(failed);
    }
  });
  el.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && event.target.id === "route-start-find") {
      event.preventDefault();
      find().catch((error) => say(esc(error.message)));
    }
  });
  el.addEventListener("submit", async (event) => {
    event.preventDefault();
    const field = el.querySelector("#route-start-name");
    const name = field.value.trim();
    if (!place) {
      say(esc(t("Choose the place on the map first.")));
      el.querySelector("[data-start-map]").focus();
      return;
    }
    if (!name) {
      say(esc(t("Give the start point a name.")));
      field.focus();
      return;
    }
    try {
      await post(editing ? `route-starts/${editing.id}` : "route-starts", { name, ...place });
      closeForm();
      await reload();
      say(esc(t("Saved.")));
      el.querySelector("[data-start-add]").focus();
    } catch (error) {
      failed(error);
    }
  });
}
