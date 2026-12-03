// Refresh by hand (#266): one small line right under the header on every page, "Updated
// 14:05 · Refresh". The time is when the page's data was drawn; Refresh draws the open page
// again in place (scroll position kept), also when automatic refresh is off and in the
// home-screen app, which has no pull-to-refresh. When a form in the page has unsaved input,
// Refresh asks first, in the line itself: "You have unsaved changes. Refresh anyway?".
// Focus comes back to the Refresh button and a polite status says "Updated".
import { esc } from "./format.js";
import { t } from "./i18n.js";

/**
 * Put the line after `header`. `refresh()` draws the page again (a promise); `dirty()` says
 * whether the page holds unsaved input; `extra`, an element shown at the start of the line
 * (the running plan revision, #267). Returns `{ stamp(text), relabel() }`.
 */
export function mountPageRefresh(header, { refresh, dirty, extra = null }) {
  const bar = document.createElement("div");
  bar.className = "page-refresh";
  bar.dataset.pageRefresh = "";
  header.after(bar);
  let time = "";
  let busy = false;

  const draw = () => {
    bar.innerHTML = `<p class="page-refresh-line"><span data-page-refresh-time></span><span aria-hidden="true" data-page-refresh-dot hidden> · </span><button class="foot-link" type="button" data-page-refresh-now aria-label="${esc(t("Refresh this page"))}">${esc(t("Refresh now"))}</button></p>
      <div class="page-refresh-ask" data-page-refresh-ask hidden><p>${esc(t("You have unsaved changes. Refresh anyway?"))}</p>
        <p class="actions"><button class="btn primary" type="button" data-page-refresh-yes>${esc(t("Refresh now"))}</button>
        <button class="btn" type="button" data-page-refresh-no>${esc(t("Cancel"))}</button></p></div>
      <span class="visually-hidden" role="status" aria-live="polite" data-page-refresh-status></span>`;
    if (extra) bar.querySelector(".page-refresh-line").prepend(extra);
  };
  const button = () => bar.querySelector("[data-page-refresh-now]");
  const ask = () => bar.querySelector("[data-page-refresh-ask]");
  const show = () => {
    bar.querySelector("[data-page-refresh-time]").textContent = time ? t("Updated {time}", { time }) : "";
    bar.querySelector("[data-page-refresh-dot]").hidden = !time;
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
    stamp(text) {
      time = text;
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
