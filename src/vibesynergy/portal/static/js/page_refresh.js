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

/**
 * Put the line after `header`. `refresh()` draws the page again (a promise); `dirty()` says
 * whether the page holds unsaved input; `extra`, an element shown at the start of the line
 * (the running plan revision, #267). Returns `{ stamp({ data, drawn, stale }), relabel() }`: `data` the time of the newest sync
 * (or ""), `drawn` the time the page was drawn, `stale` `{ source, hours }` or null.
 */
export function mountPageRefresh(header, { refresh, dirty, extra = null }) {
  const bar = document.createElement("div");
  bar.className = "page-refresh";
  bar.dataset.pageRefresh = "";
  header.after(bar);
  let stamped = { data: "", drawn: "", stale: null };
  let busy = false;

  const draw = () => {
    bar.innerHTML = `<p class="page-refresh-line"><span data-page-refresh-time></span><span aria-hidden="true" data-page-refresh-dot hidden> · </span><a class="foot-link" href="#/settings/data/sources" data-page-refresh-stale hidden></a><span aria-hidden="true" data-page-refresh-dot2 hidden> · </span><button class="foot-link" type="button" data-page-refresh-now aria-label="${esc(t("Refresh this page"))}">${esc(t("Refresh now"))}</button></p>
      <div class="page-refresh-ask" data-page-refresh-ask hidden><p>${esc(t("You have unsaved changes. Refresh anyway?"))}</p>
        <p class="actions"><button class="btn primary" type="button" data-page-refresh-yes>${esc(t("Refresh now"))}</button>
        <button class="btn" type="button" data-page-refresh-no>${esc(t("Cancel"))}</button></p></div>
      <span class="visually-hidden" role="status" aria-live="polite" data-page-refresh-status></span>`;
    if (extra) bar.querySelector(".page-refresh-line").prepend(extra);
  };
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
    bar.querySelector("[data-page-refresh-dot2]").hidden = !shown && !stale;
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
