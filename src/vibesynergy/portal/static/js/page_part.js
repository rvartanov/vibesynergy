// A whole page of the menu under an answer in the chat (#1049): the page's own render, drawn in
// `host`. The page may stand behind the chat, or twice in a conversation, so what belongs to
// one document gets a name of its own here: ids, what points to them, and the groups of
// <details>. A choice that changes the page's address (a period, a sport) draws it again in
// place; the address stays.
import { disposeChart } from "./charts.js";
import { watchTables } from "./scroll_tables.js";

const PAGES = {
  zones: { load: () => import("./pages/zones.js") },
  gear: { load: () => import("./pages/gear.js") },
  lab: { load: () => import("./pages/lab.js") },
  form: { load: () => import("./pages/zones.js"), args: ["form"] },
  bests: { load: () => import("./pages/zones.js"), args: ["bests"] },
  progress: { load: () => import("./pages/planning.js"), args: ["progress"] },
  events: { load: () => import("./pages/planning.js"), args: ["events"] },
};
const POINTS = ["id", "for", "aria-labelledby", "aria-describedby", "aria-controls", "list"];

/** Every id in `root`, now and later, starts with `uid`; code that looks one up uses its end. */
export function ownIds(root, uid) {
  const mark = `${uid}--`;
  const own = (el) => {
    if (el.closest("svg")) return; // a chart names its own parts
    const names = el.localName === "details" ? [...POINTS, "name"] : POINTS;
    for (const name of names) {
      const now = el.getAttribute(name);
      if (!now) continue;
      const next = now.split(/\s+/).map((id) => (id.startsWith(mark) ? id : mark + id)).join(" ");
      if (next !== now) el.setAttribute(name, next);
    }
  };
  const all = (el) => [el, ...el.querySelectorAll("*")].forEach(own);
  const look = new MutationObserver((records) => {
    for (const { type, target, addedNodes } of records) {
      if (type === "attributes") own(target);
      else for (const node of addedNodes) if (node.nodeType === 1) all(node);
    }
  });
  look.observe(root, { childList: true, subtree: true, attributes: true, attributeFilter: [...POINTS, "name"] });
  return () => look.disconnect();
}

/** Draw `page` in `host`; `place` names this answer, for what is typed and not saved yet; gives {clear, redraw} for its charts. */
export async function mountPage(host, { page, meta, uid, place }) {
  const { load, args = [] } = PAGES[page];
  const { render } = await load();
  const view = document.createElement("div");
  view.className = "page-part";
  view.dataset.draftPlace = place;
  view.dataset.keepCharts = ""; // the page behind the chat does not take them along
  host.append(view);
  const stop = ownIds(view, uid);
  watchTables(view);
  let query = new URLSearchParams();
  let turn = 0;
  const wipe = () => view.querySelectorAll("[_echarts_instance_]").forEach(disposeChart);
  const draw = async () => {
    const mine = ++turn;
    const held = view.contains(document.activeElement) ? document.activeElement.name : "";
    view.style.minHeight = `${view.offsetHeight}px`; // what is below does not jump
    wipe();
    const title = document.title;
    const done = render(view, {
      args,
      query,
      meta,
      stale: () => mine !== turn || !host.isConnected,
      go: (address) => {
        query = new URLSearchParams(address.split("?")[1] || "");
        draw();
      },
      reload: draw,
    });
    document.title = title; // set by the page before it waits for anything
    await done;
    if (mine !== turn) return;
    view.style.minHeight = "";
    if (held) view.querySelector(`[name="${CSS.escape(held)}"]`)?.focus({ preventScroll: true });
  };
  await draw();
  return {
    clear: () => {
      stop();
      wipe();
    },
    // Another theme draws the charts again, not a form that is being filled in.
    redraw: () => view.querySelector("[_echarts_instance_]") && !view.querySelector("form[data-keep]") && draw(),
  };
}
