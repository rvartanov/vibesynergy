// What stays open over every page (the chat) redraws its charts and maps itself when the colour
// theme changes: their colours are read when they are drawn.
export function followTheme(redraw) {
  new MutationObserver(redraw).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme", "data-palette"] });
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", redraw);
}
