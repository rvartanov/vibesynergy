// The coach screen (#/focus, #1045): a small overview on top and the main chat below it. The
// chat is the same conversation as in the chat window (chat.js); the words of the overview
// come from coach_screen.js. docs/design/coach-screen.md
import { get, newReads } from "../api.js";
import { ahead, askedToday, facts, keepAsked, keepCoachScreen, statusLine, suggestions } from "../coach_screen.js";
import { adviceLevel, verdictHtml } from "../daily_advice.js";
import { addDays, esc } from "../format.js";
import { t } from "../i18n.js";
import { bindSetupGuide, setupGuideHtml } from "../setup_guide.js";
import { checkinComplete, mountQuickLog } from "../quicklog.js";
import { weekChatRequest } from "../week_chat.js";

const REFRESH_MS = 5 * 60_000;
const MOST_BUTTONS = 4;
const WIDE = "(min-width: 900px)"; // the overview beside the chat, with room for parts of the app
const RETURN_MS = 60_000; // back in the app: not again within a minute

let screen = null; // {root, chat, close}

const icon = (path) => `<svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="${path}"/></svg>`;

function askHtml(item, className, ai) {
  const inner = `<span class="sub">${esc(item.label)}</span> <b>${esc(item.value)}</b>`;
  const attrs = `class="focus-ask ${className}" data-focus-item="${item.id}"`;
  return ai ? `<button type="button" ${attrs} data-ask="${esc(item.ask)}"${item.show ? ` data-show="${esc(item.show)}"` : ""} title="${esc(item.ask)}">${inner}</button>` : `<a href="${item.href}" ${attrs}>${inner}</a>`;
}

// The app's own week, activities and month under the overview (chat_parts.js draws them, as in
// the chat): beside the chat on a wide screen, behind one row on a small one.
function partsHtml() {
  const rows = [["week", t("This week")], ["activities", t("Last 7 days")], ["month", t("This month")]];
  return `<details class="focus-all" data-focus-all hidden><summary>${esc(t("Week, activities and month"))}</summary>
    ${rows.map(([part, label]) => `<details class="focus-part" name="focus-parts" data-focus-part="${part}"><summary>${esc(label)}</summary><div data-focus-slot></div></details>`).join("")}</details>`;
}

export async function render(view, { meta, stale }) {
  if (screen?.root.isConnected) return screen.refresh(meta);
  screen?.close();
  const { mountChat, fitTo } = await import("../chat.js");
  if (stale()) return;
  document.title = `${t("Coach screen")} · VibeSynergy`;
  view.innerHTML = `<div class="focus-page">
    <section class="focus-top" aria-label="${esc(t("Overview"))}">
      <div class="focus-head"><div class="focus-status"><h1 data-focus-status>${esc(t("Today"))}</h1><p class="sub" data-focus-verdict></p></div>
        <button type="button" class="focus-fold" aria-expanded="true" aria-controls="focus-more" aria-label="${esc(t("Overview"))}" title="${esc(t("Overview"))}">${icon("m6 9 6 6 6-6")}</button>
        <button type="button" class="focus-close" aria-label="${esc(t("Back to the full app"))}" title="${esc(t("Back to the full app"))}">${icon("M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z")}</button></div>
      <div id="focus-more" data-focus-more><div data-focus-now><p class="sub" role="status">${esc(t("Loading…"))}</p></div>${partsHtml()}</div>
    </section>
    <section class="focus-chat" aria-label="${esc(t("Conversation with the AI coach"))}" data-focus-chat></section>
    <dialog class="quick-dialog" aria-labelledby="focus-checkin-title"><div class="quick-head"><h2 id="focus-checkin-title">${esc(t("Check-in"))}</h2><button class="btn" type="button" data-checkin-close>${esc(t("Close"))}</button></div><div data-checkin-body></div></dialog></div>`;
  const root = view.querySelector(".focus-page");
  const top = root.querySelector(".focus-top");
  const foldButton = root.querySelector(".focus-fold");
  const more = root.querySelector("[data-focus-now]");
  const all = root.querySelector("[data-focus-all]");
  const roomy = window.matchMedia(WIDE);
  const host = root.querySelector("[data-focus-chat]");
  const chat = mountChat(host, null);
  const dialog = root.querySelector("dialog");
  // The buttons that fit this moment, right above the message field.
  const buttons = document.createElement("div");
  buttons.className = "focus-buttons";
  buttons.setAttribute("role", "group");
  buttons.setAttribute("aria-label", t("Suggestions"));
  host.querySelector("[data-chat-form]").before(buttons);
  let info = meta;
  let offered = [];
  let today = meta.data.today;
  let ai = Boolean(meta.data.coach_chat);
  let drawn = "";
  let at = 0;

  const showPart = async (row) => {
    row.dataset.drawn = "";
    const slot = row.querySelector("[data-focus-slot]");
    if (!slot.children.length) slot.innerHTML = `<p class="sub" role="status">${esc(t("Loading…"))}</p>`;
    const part = row.dataset.focusPart;
    try {
      const { drawPart } = await import("../chat_parts.js");
      await drawPart(slot, part === "activities" ? { part, date: addDays(today, -6), end: today } : { part, date: today }, () => refresh(), { keep: true });
    } catch (error) {
      console.error("Part failed to load", error);
      delete row.dataset.drawn; // opened again, it tries again
      slot.innerHTML = `<p class="sub">${esc(t("This part could not load"))}</p>`;
    }
  };
  // Beside the chat the week is open at once; on a small screen all of it stays folded.
  const place = () => {
    all.open = roomy.matches;
    if (roomy.matches && !all.querySelector("[data-focus-part][open]")) all.querySelector("[data-focus-part]").open = true;
  };
  // With every refresh the open part reads again and the others do when opened: a change in the
  // plan, an activity that came in. What did not change stays as it stands (`keep`).
  const drawParts = () => {
    const first = all.hidden;
    all.hidden = false;
    if (first) place();
    for (const row of all.querySelectorAll("[data-focus-part]")) {
      const had = "drawn" in row.dataset;
      delete row.dataset.drawn;
      if (had && row.open) showPart(row);
    }
  };

  const fold = (small) => {
    top.classList.toggle("is-small", small);
    foldButton.setAttribute("aria-expanded", String(!small));
  };
  // As many as fit on one line, four at most: the first ones matter most.
  const drawButtons = () => {
    const held = buttons.contains(document.activeElement);
    const list = offered.filter((x) => ai || !x.ask).slice(0, MOST_BUTTONS);
    buttons.innerHTML = list.map((x) => `<button type="button" class="btn" data-suggest="${esc(x.id)}"${x.ask ? ` title="${esc(x.ask)}"` : ""}>${esc(x.label)}</button>`).join("");
    while (buttons.children.length > 1 && buttons.lastElementChild.offsetTop > buttons.firstElementChild.offsetTop) buttons.lastElementChild.remove();
    buttons.hidden = !buttons.children.length;
    if (held) buttons.firstElementChild?.focus();
  };
  const wide = new ResizeObserver(() => drawButtons());
  const refresh = async (fresh = null) => {
    if (fresh) {
      info = fresh;
      today = fresh.data.today;
      ai = Boolean(fresh.data.coach_chat);
    }
    at = Date.now();
    newReads(); // something changed: not what was on its way before that
    const [board, upcoming, day, setup] = await Promise.all([get("dashboard"), get("upcoming"), get("today", { date: today }), get("setup")].map((reply) => reply.then((r) => r.data, () => null)));
    if (!root.isConnected) return;
    const d = board || {};
    const status = d.onboarding ? t("Welcome") : statusLine(d);
    // The first steps, until they are done or put away: here while there is nothing else to see
    // or no AI coach yet, else a button under the chat (the chat needs the room).
    const steps = Boolean(setup) && !setup.complete && !setup.dismissed;
    const guide = d.onboarding || !ai ? setupGuideHtml(setup, { open: Boolean(d.onboarding), ask: ai }) : "";
    const html = !board || !upcoming
      ? `<p class="notice error">${esc(t("This part could not load"))} <button type="button" class="btn" data-focus-retry>${esc(t("Retry"))}</button></p>`
      : d.onboarding
        ? guide || `<p>${esc(t("Connect a source to see how you are doing."))} <a href="#/settings/data/sources">${esc(t("Connect a source"))}</a></p>`
        : `<div class="focus-facts">${facts(d).map((x) => askHtml(x, "focus-fact", ai)).join("")}</div>${ahead(upcoming.days, today).map((x) => askHtml(x, "focus-row", ai)).join("")}${guide}`;
    root.querySelector("[data-focus-status]").textContent = status;
    const view = d.advice?.view;
    root.querySelector("[data-focus-verdict]").innerHTML = view ? verdictHtml(view, "span") : "";
    top.className = `focus-top verdict ${adviceLevel(d.advice)}${top.classList.contains("is-small") ? " is-small" : ""}`;
    if (board && !d.onboarding) {
      offered = suggestions({ d, days: upcoming?.days, today, hour: new Date().getHours(), asked: askedToday(today), steps, checkin: !day || checkinComplete(day.day?.journal?.checkin) });
      drawButtons();
      drawParts();
    }
    if (html === drawn) return;
    drawn = html;
    const held = more.contains(document.activeElement) ? document.activeElement.dataset.focusItem : "";
    more.innerHTML = html;
    bindSetupGuide(more, () => refresh());
    if (held) more.querySelector(`[data-focus-item="${held}"]`)?.focus();
  };
  const fit = () => fitTo(document.body);
  const seen = () => {
    if (!document.hidden && Date.now() - at > RETURN_MS) refresh();
  };
  const timer = setInterval(() => document.hidden || refresh(), REFRESH_MS);
  const close = () => {
    clearInterval(timer);
    wide.disconnect();
    window.removeEventListener("vibesynergy-diary-changed", changed);
    document.removeEventListener("visibilitychange", seen);
    window.removeEventListener("hashchange", left);
    window.removeEventListener("vibesynergy-language", close);
    roomy.removeEventListener("change", place);
    window.visualViewport?.removeEventListener("resize", fit);
    window.visualViewport?.removeEventListener("scroll", fit);
    chat.destroy();
    screen = null;
    root.remove(); // a new language draws it anew
  };
  const changed = () => refresh();
  const left = () => {
    if (!location.hash.startsWith("#/focus")) close();
  };
  screen = { root, refresh, close };
  document.addEventListener("visibilitychange", seen);
  window.addEventListener("hashchange", left);
  window.addEventListener("vibesynergy-language", close);
  window.addEventListener("vibesynergy-diary-changed", changed);
  roomy.addEventListener("change", place);
  window.visualViewport?.addEventListener("resize", fit);
  window.visualViewport?.addEventListener("scroll", fit);
  fit();

  // Drawn when opened, once per refresh; `toggle` does not bubble.
  all.addEventListener("toggle", (event) => {
    const row = event.target.closest("[data-focus-part]");
    if (row?.open && !("drawn" in row.dataset)) showPart(row);
  }, true);
  // "Discuss the week" goes to the conversation on this screen, not to the chat window.
  all.addEventListener("click", (event) => {
    const talk = event.target.closest("[data-week-talk]");
    if (!talk) return;
    event.stopPropagation();
    const { text, form } = weekChatRequest(talk.dataset.weekTalk);
    chat.talk();
    chat.sendMessage(text, form, { alone: true });
  }, true);
  foldButton.addEventListener("click", () => fold(!top.classList.contains("is-small")));
  root.querySelector(".focus-close").addEventListener("click", () => {
    keepCoachScreen(false);
    location.hash = "#/dashboard";
  });
  more.addEventListener("click", (event) => {
    if (event.target.closest("[data-focus-retry]")) refresh();
    const ask = event.target.closest("[data-ask]");
    if (ask) {
      chat.talk();
      chat.sendMessage(ask.dataset.ask, null, { alone: true, show: ask.dataset.show || null });
    }
  });
  buttons.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-suggest]");
    const item = offered.find((x) => x.id === button?.dataset.suggest);
    if (!item) return;
    if (item.ask) {
      if (!(await chat.sendMessage(item.ask, null, { alone: true, show: item.show || null }))) return;
      keepAsked(today, item.id);
      offered = offered.filter((x) => x.id !== item.id); // a refresh meanwhile made new ones
      drawButtons();
      return;
    }
    const slot = document.createElement("div");
    slot.innerHTML = `<p class="sub" role="status">${esc(t("Loading…"))}</p>`;
    dialog.querySelector("[data-checkin-body]").replaceChildren(slot);
    dialog.showModal();
    try {
      await mountQuickLog(slot, info, () => !dialog.open, { variant: "checkin" });
    } catch (error) {
      slot.innerHTML = `<p class="notice error" role="alert">${esc(t(error.message || "This part could not load right now."))}</p>`;
    }
  });
  dialog.querySelector("[data-checkin-close]").addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => refresh());
  // Talking: the chat gets the room. An answer may have changed the plan: read it again.
  host.addEventListener("focusin", (event) => event.target.matches("[data-chat-input]") && fold(true));
  host.addEventListener("chat-sent", () => fold(true));
  host.addEventListener("chat-answered", () => refresh());
  host.addEventListener("part-changed", () => refresh());
  wide.observe(host);
  wide.observe(buttons); // back after typing: fit them again
  await Promise.all([refresh(), chat.load()]);
}
