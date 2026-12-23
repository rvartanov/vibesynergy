// The map every page shares: MapLibre, loaded only when a map is shown (#208), and the
// OpenStreetMap tiles through the portal's own cache.
import { meta } from "./api.js";

let mapLibrary = null;

/** A colour role of the theme; here too, so that a map does not load the charts. */
export function cssToken(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(`--${name}`).trim();
}

/** MapLibre with its stylesheet, which goes before the portal's own. */
export function loadMapLibrary() {
  if (!mapLibrary) {
    const href = new URL("../vendor/maplibre/maplibre-gl.css", import.meta.url).href;
    if (!document.querySelector(`link[href="${href}"]`)) {
      const link = document.createElement("link");
      link.rel = "stylesheet";
      link.href = href;
      document.head.insertBefore(link, document.head.querySelector('link[rel="stylesheet"]'));
    }
    mapLibrary = import("../vendor/maplibre/maplibre-gl.mjs").catch((error) => {
      mapLibrary = null; // a later visit tries again
      throw error;
    });
  }
  return mapLibrary;
}

/**
 * A map in `box` to choose one spot: a tap, or Enter for the centre. `onPick` gets
 * { latitude, longitude }; `chosen` is marked from the start. Null when `gone()` once it has loaded.
 */
export async function pickMap(box, { from, zoom = 14, chosen = null, gone, onPick }) {
  const [maplibregl, m] = await Promise.all([loadMapLibrary(), meta()]);
  if (gone() || !box.isConnected) return null;
  const map = new maplibregl.Map({
    container: box,
    style: mapStyle(m.data.tiles),
    center: from ? [from.longitude, from.latitude] : [5, 50],
    zoom: from ? zoom : 4,
    attributionControl: { compact: true },
  });
  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
  const marker = new maplibregl.Marker({ color: cssToken("action") });
  const pick = ({ lng, lat }) => {
    marker.setLngLat([lng, lat]).addTo(map);
    onPick({ latitude: lat, longitude: lng });
  };
  if (chosen) marker.setLngLat([chosen.longitude, chosen.latitude]).addTo(map);
  map.on("click", (event) => pick(event.lngLat));
  // The library listens for the arrow keys on its canvas, so that is what gets the focus and the name.
  const canvas = map.getCanvas();
  const focused = document.activeElement === box;
  for (const name of ["role", "aria-label", "aria-describedby"]) {
    canvas.setAttribute(name, box.getAttribute(name));
    box.removeAttribute(name);
  }
  box.removeAttribute("tabindex");
  if (focused) canvas.focus();
  box.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" || event.target.closest("button, a, summary")) return;
    event.preventDefault();
    pick(map.getCenter());
  });
  return map;
}

/** Focus the map of `pickMap` in `box`, also while it still loads. */
export function focusMap(box) {
  (box.querySelector("canvas") || box).focus();
}

/** The map style for the tile address `tiles` (from /api/meta), in light or dark. */
export function mapStyle(tiles) {
  const dark = getComputedStyle(document.documentElement).colorScheme === "dark";
  return {
    version: 8,
    sources: {
      osm: {
        type: "raster",
        // Plain concatenation: new URL() would encode the {z}/{x}/{y} placeholders.
        // MapLibre needs an absolute address; the local cache's is relative to the page.
        tiles: [/^https?:/.test(tiles) ? tiles : `${new URL(".", document.baseURI).href}${tiles}`],
        tileSize: 256,
        maxzoom: 19,
        attribution: '© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors',
      },
    },
    layers: [
      {
        id: "osm",
        type: "raster",
        source: "osm",
        paint: dark ? { "raster-brightness-max": 0.55, "raster-saturation": -0.6 } : { "raster-saturation": -0.3 },
      },
    ],
  };
}
