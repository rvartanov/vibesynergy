// Only tables that scroll (too wide, or long in a box of a fixed height) enter the tab order; their own scroll area stays reachable at zoom.
import { t } from "./i18n.js";

function prepare(root) {
  for (const wrap of root.querySelectorAll(".table-wrap")) {
    // A single pixel still shows a scrollbar. Axe then treats the region as scrollable.
    if (wrap.scrollWidth > wrap.clientWidth || wrap.scrollHeight > wrap.clientHeight) {
      wrap.tabIndex = 0;
      if (!wrap.getAttribute("aria-label")) {
        wrap.setAttribute("aria-label", wrap.closest(".card, section")?.querySelector("h2, h3")?.textContent || t("Data table"));
      }
    } else {
      wrap.removeAttribute("tabindex");
      wrap.removeAttribute("aria-label");
    }
  }
}

/** Keep the tables in `root` so, also those drawn later; returns the check to run again.
 * Measured after layout: a mutation can fire before the table has its final width. */
export function watchTables(root) {
  let frame = 0;
  const later = () => {
    frame ||= requestAnimationFrame(() => {
      frame = 0;
      prepare(root);
    });
  };
  new MutationObserver(later).observe(root, { childList: true, subtree: true });
  new ResizeObserver(later).observe(root);
  return later;
}
