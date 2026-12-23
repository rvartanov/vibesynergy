// The map every page shares: MapLibre, loaded only when a map is shown (#208), and the
// OpenStreetMap tiles through the portal's own cache.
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
