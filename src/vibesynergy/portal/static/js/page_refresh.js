// Refresh by hand (#266): one small line right under the header on every page, "Data from
// 14:05 · Refresh" (#271). The time is the newest sync of the data, not when the page was
// drawn (that is in the tooltip and read to screen readers); a source that is behind adds
// "Garmin 7 h old", linking to Settings → Sources. Refresh draws the open page
// again in place (scroll position kept), also when automatic refresh is off and in the
// home-screen app, which has no pull-to-refresh. When a form in the page has unsaved input,
// Refresh asks first, in the line itself: "You have unsaved changes. Refresh anyway?".
// Focus comes back to the Refresh button and a polite status says "Updated".
import { esc, sourceName } from "./format.js";
import { t } from "./i18n.js";

const svg = (body) => `<svg class="ds-i" xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">${body}</svg>`;
// Lucide "rotate-cw", "chevrons-down-up" and "chevrons-up-down" (ISC licence, as icons/lucide).
const ICON_BODIES = {
  "rotate-cw": svg('<path d="M21 12a9 9 0 1 1-9-9c2.52 0 4.93 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/>'),
  "chevrons-down-up": svg('<path d="m7 20 5-5 5 5"/><path d="m7 4 5 5 5-5"/>'),
  "chevrons-up-down": svg('<path d="m7 15 5 5 5-5"/><path d="m7 9 5-5 5 5"/>'),
};

/**
 * Put the line after `header`. `refresh()` draws the page again (a promise); `dirty()` says
 * whether the page holds unsaved input; `extra`, an element shown at the start of the line
 * (the running plan revision, #267). Returns `{ stamp({ data, drawn, stale }), relabel() }`: `data` the time of the newest sync
 * (or ""), `drawn` the time the page was drawn, `stale` `{ source, hours }` or null.
 */
export function mountPageRefresh(header, { refresh, dirty, extra = null, onCompact = () => {} }) {
  const bar = document.createElement("div");
  bar.className = "page-refresh";
  bar.dataset.pageRefresh = "";
  header.after(bar);
  let stamped = { data: "", drawn: "", stale: null };
  let busy = false;
  let compact = { available: false, on: true };

  const draw = () => {
    bar.innerHTML = `<p class="page-refresh-line"><span class="page-refresh-buttons">${iconButton("rotate-cw", t("Refresh this page"), "data-page-refresh-now")}${iconButton(compact.on ? "chevrons-down-up" : "chevrons-up-down", t("Compact"), "data-page-compact", compact.on)}</span><span data-page-refresh-time></span><span aria-hidden="true" data-page-refresh-dot hidden> · </span><a class="foot-link" href="#/settings/data/sources" data-page-refresh-stale hidden></a></p>
      <div class="page-refresh-ask" data-page-refresh-ask hidden><p>${esc(t("You have unsaved changes. Refresh anyway?"))}</p>
        <p class="actions"><button class="btn primary" type="button" data-page-refresh-yes>${esc(t("Refresh now"))}</button>
        <button class="btn" type="button" data-page-refresh-no>${esc(t("Cancel"))}</button></p></div>
      <span class="visually-hidden" role="status" aria-live="polite" data-page-refresh-status></span>`;
    if (extra) bar.querySelector(".page-refresh-buttons").after(extra);
  };
  // A small icon button with an accessible name and a tooltip (#618).
  function iconButton(name, label, attr, pressed) {
    const press = pressed === undefined ? "" : ` aria-pressed="${pressed}"`;
    return `<button class="btn icon-btn" type="button" ${attr} aria-label="${esc(label)}" title="${esc(label)}"${press}>${ICON_BODIES[name]}</button>`;
  }
  const button = () => bar.querySelector("[data-page-refresh-now]");
  const ask = () => bar.querySelector("[data-page-refresh-ask]");
  const show = () => {
    const { data, drawn, stale } = stamped;
    const time = bar.querySelector("[data-page-refresh-time]");
    // No sync yet (a new install): the only time there is, when the page was drawn.
    const shown = data ? t("Data from {time}", { time: data }) : drawn ? t("Updated {time}", { time: drawn }) : "";
    time.textContent = shown;
    // When the page was drawn: in the tooltip, and after the time for screen readers.
    time.title = data && drawn ? t("Page drawn at {time}", { time: drawn }) : "";
    if (drawn) {
      const note = document.createElement("span");
      note.className = "visually-hidden";
      note.textContent = ` (${t("Page drawn at {time}", { time: drawn })})`;
      if (data) time.append(note);
    }
    const link = bar.querySelector("[data-page-refresh-stale]");
    link.hidden = !stale;
    link.textContent = stale ? t("{source} {n} h old", { source: sourceName(stale.source), n: stale.hours }) : "";
    bar.querySelector("[data-page-refresh-dot]").hidden = !shown || !stale;
    const toggle = bar.querySelector("[data-page-compact]");
    toggle.hidden = !compact.available;
    toggle.setAttribute("aria-pressed", String(compact.on));
    toggle.title = compact.on ? t("Compact: one part open. Show all parts open") : t("All parts open. Show compact");
  };
  const say = (text) => {
    bar.querySelector("[data-page-refresh-status]").textContent = text;
  };

  const run = async () => {
    if (busy) return;
    busy = true;
    ask().hidden = true;
    button().setAttribute("aria-busy", "true");
    say("");
    try {
      await refresh();
    } finally {
      busy = false;
      button().removeAttribute("aria-busy");
      button().focus({ preventScroll: true });
      say(t("Updated"));
    }
  };
  const cancel = () => {
    ask().hidden = true;
    button().focus({ preventScroll: true });
  };

  bar.addEventListener("click", (event) => {
    if (event.target.closest("[data-page-refresh-now]")) {
      if (busy) return;
      if (dirty()) {
        ask().hidden = false;
        bar.querySelector("[data-page-refresh-no]").focus();
      } else run();
    } else if (event.target.closest("[data-page-refresh-yes]")) run();
    else if (event.target.closest("[data-page-refresh-no]")) cancel();
    else if (event.target.closest("[data-page-compact]")) onCompact(!compact.on);
  });
  bar.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !ask().hidden) {
      event.preventDefault();
      cancel();
    }
  });
  draw();
  show();

  return {
    stamp(next) {
      stamped = { data: "", drawn: "", stale: null, ...next };
      show();
    },
    // The Compact button: shown when the page has collapsible parts; `on` is Compact.
    compact(next) {
      if (next.available === compact.available && next.on === compact.on) return;
      compact = next;
      // Drawn again for the other icon: an open question, a running refresh and the focus stay.
      const open = !ask().hidden;
      const active = document.activeElement;
      const focused = ["data-page-compact", "data-page-refresh-now", "data-page-refresh-yes", "data-page-refresh-no"].find((attr) => active?.hasAttribute?.(attr));
      draw();
      show();
      ask().hidden = !open;
      if (busy) button().setAttribute("aria-busy", "true");
      if (focused) bar.querySelector(`[${focused}]`).focus({ preventScroll: true });
    },
    relabel() {
      const open = !ask().hidden;
      const focused = document.activeElement?.closest?.("[data-page-refresh]") ? document.activeElement : null;
      draw();
      show();
      ask().hidden = !open;
      if (focused) (open ? bar.querySelector("[data-page-refresh-no]") : button()).focus({ preventScroll: true });
    },
  };
}
