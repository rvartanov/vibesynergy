// Portal shell: hash routes (#/dashboard, #/dashboard/2026-09-25, …), theme switch, footer.
import { get, invalidateMeta, newReads, post, meta, prefs as loadAllPrefs, setMetaMaxAge } from "./api.js";
import { autoRefreshAllowed, calendarDay, shouldAutoRefresh } from "./refresh_policy.js";
import { holdsInput, markClean, watchEdits } from "./dirty_forms.js";
import { restoreTyped, watchLogin } from "./login_again.js";
import { watchBack } from "./dialog_back.js";
import { connectionLost, isImportFailure, showNoConnection } from "./connection.js";
import { bindBugReport } from "./bugreport.js";
import { esc, setLocalisation, timeOfDay } from "./format.js";
import { coachScreenOn, keepCoachScreen } from "./coach_screen.js";
import { mountPushOpen, openPending } from "./push_open.js";
import { dataFreshness } from "./data_freshness.js";
import { mountPageRefresh } from "./page_refresh.js";
import { mountRevisionStatus } from "./revision_status.js";
import { versionLinkHtml } from "./about_version.js";
import { hideNews, showNews } from "./release_news.js";
import { applyOpenParts, chooseCompact, compactOn, loadOpenParts, screenDrawn, startScreen, watchOpenParts } from "./open_parts.js";
import { forgetView, openKeys, rememberView, reopen, restoreScroll, takeView } from "./view_memory.js";
import { setLanguage, storedLanguage, t } from "./i18n.js";
import { REDIRECTS, START_PAGES, coachSettingsRedirect, drawMore, drawNav, drawTabs, formQuery, limitTo, loadPrefs, markCurrent, settingsRoute, sharedStart, startHasContent } from "./nav.js";
import { applyCompact, oneOpenPerGroup, scrollOnOpen } from "./accordion.js";
import { watchTables } from "./scroll_tables.js";
import { alertKey, isUnread, listedAlerts } from "./screen_alerts.js";
import { applyPalette, applyTheme, persistPalette, storedPalette, storedTheme } from "./theme.js";
// One open collapsible per named group, on every page (#334): `<details name="…">`.
oneOpenPerGroup(document);
scrollOnOpen(document, "details[name]");

const PAGE_LOADERS = {
  dashboard: () => import("./pages/dashboard.js"),
  focus: () => import("./pages/focus.js"),
  activities: () => import("./pages/activities.js"),
  activity: () => import("./pages/activity.js"),
  metrics: () => import("./pages/metrics.js"),
  planning: () => import("./pages/planning.js"),
  schedule: () => import("./pages/schedule.js"),
  zones: () => import("./pages/zones.js"),
  inbox: () => import("./pages/inbox.js"),
  search: () => import("./pages/search.js"),
  gear: () => import("./pages/gear.js"),
  routes: () => import("./pages/routes.js"),
  workouts: () => import("./pages/workouts.js"),
  coach: () => import("./pages/coach.js"),
  diary: () => import("./pages/diary.js"),
  recovery: () => import("./pages/recovery.js"),
  injuries: () => import("./pages/injuries.js"),
  body: () => import("./pages/body.js"),
  lab: () => import("./pages/lab.js"),
  correlations: () => import("./pages/correlations.js"),
  sql: () => import("./pages/sql.js"),
  settings: () => import("./pages/settings.js"),
  data: () => import("./pages/data.js"),
  sources: () => import("./pages/sources.js"),
  history: () => import("./pages/history.js"),
  kb: () => import("./pages/kb.js"),
};
const CHART_PAGES = new Set([
  "dashboard", "metrics", "sql", "planning", "activity", "body", "correlations",
  "recovery", "injuries", "zones", "lab",
]);
let chartsLoaded = false;

async function disposeCharts() {
  if (!chartsLoaded) return;
  const { disposeAll } = await import("./charts.js");
  disposeAll();
}

const view = document.getElementById("view");
document.querySelector(".skip-main").addEventListener("click", () => view.focus());
window.addEventListener("resize", watchTables(view));
const header = document.querySelector("header.top");
watchLogin(header, view);
const nav = header.querySelector("nav.homes");
// On a phone the homes are a bar fixed to the bottom edge. A fixed element inside the sticky
// header scrolls along with it in some mobile browsers (the header is its own layer there), so
// at phone width the one nav element lives at the end of the body, outside the header, and goes
// back to its place in the header on a wider screen. Keep the query equal to the one in design.css.
{
  const anchor = document.createComment("homes");
  nav.before(anchor);
  const phone = window.matchMedia("(max-width: 600px)");
  const place = () => {
    if (phone.matches) document.body.append(nav);
    else anchor.after(nav);
  };
  place();
  phone.addEventListener("change", place);
}
const tabsNav = document.querySelector("nav.home-tabs");
const more = header.querySelector(".more");
const moreToggle = more.querySelector(".more-toggle");
const moreMenu = more.querySelector(".more-menu");
let renderId = 0;

// A page module that can't be imported usually means a deploy replaced the files of this
// open tab: reload once to get the new version. Not twice within a minute, so a real outage
// shows its error instead of looping. Never while a form in the page has unsaved input
// (#266): then the "New version available" notice shows and the page stays as it is.
// Not called while the server does not answer: a reload would lose the app (#1177).
function reloadAfterDeploy(error) {
  if (!isImportFailure(error)) return false;
  if (holdsInput(view)) {
    showVersionNotice();
    return true;
  }
  try {
    const last = Number(sessionStorage.getItem("vibesynergy-module-reload") || 0);
    if (Date.now() - last < 60_000) return false;
    sessionStorage.setItem("vibesynergy-module-reload", String(Date.now()));
  } catch {
    return false;
  }
  window.location.reload();
  return true;
}

// Check the current deployment without replacing an open form or moving keyboard focus.
const loadedBuild = document.documentElement.dataset.buildId;
function showVersionNotice() {
  if (document.querySelector(".version-notice")) return;
  const notice = document.createElement("div");
  notice.className = "notice version-notice";
  notice.setAttribute("role", "status");
  notice.setAttribute("aria-live", "polite");
  const message = document.createElement("span");
  message.textContent = t("New version available");
  const reload = document.createElement("button");
  reload.type = "button";
  reload.className = "btn primary";
  reload.textContent = t("Reload");
  reload.addEventListener("click", () => window.location.reload());
  notice.append(message, reload);
  header.after(notice);
}
async function checkVersion() {
  if (!loadedBuild || document.hidden || document.querySelector(".version-notice")) return;
  try {
    const response = await fetch("version", { cache: "no-store" });
    if (!response.ok || (await response.json()).build_id === loadedBuild) return;
    showVersionNotice();
  } catch {
    // An offline browser can keep using the open page and check again later.
  }
}
setInterval(checkVersion, 3 * 60_000);
document.addEventListener("visibilitychange", checkVersion);
window.addEventListener("online", checkVersion);

// "#/activities?sport=cycling" -> {name: "activities", args: [], query: URLSearchParams}
function route() {
  const [path, search = ""] = location.hash.replace(/^#\/?/, "").split("?");
  const [name = "dashboard", ...args] = path.split("/").filter(Boolean);
  return { name, args: args.map(decodeURIComponent), query: new URLSearchParams(search) };
}

// Behind a share link: only the link's pages are in the menu, and a banner says whose view
// this is. The server enforces the same limits; this only keeps the page honest.
let sharedPages = null;
let sharedWrite = false;
const openPartsLoaded = loadOpenParts(); // which sections each screen opens with (#960)
let newsAsked = false; // the "What changed" card is asked for once per page load
// The offline page: only in the owner's own portal at the root, never in a shared
// view. A failed registration changes nothing about the page.
let offlineRegistered = false;
function registerOffline(isShared) {
  if (isShared || !("serviceWorker" in navigator) || location.pathname !== "/") return;
  navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(() => {});
}

function applyShare(link) {
  if (!link || sharedPages) return;
  sharedPages = new Set(link.pages);
  sharedWrite = Boolean(link.can_write);
  const start = startHasContent(link.pages, sharedWrite) ? ["dashboard"] : [];
  const also = { data: "history", history: "data", training: "planning", plan: "planning" };
  limitTo([...link.pages, ...start, ...link.pages.map((p) => also[p]).filter(Boolean)]);
  drawNav(nav);
  if (!drawMore(moreMenu)) more.remove(); // only Insight pages the link shares
  header.querySelectorAll(".gear, .inbox-link").forEach((el) => el.remove()); // settings, inbox
  document.querySelector(".foot-actions")?.remove(); // reporting a bug is the owner's
  document.querySelector(".brand").setAttribute("href", `#/${sharedStart(link.pages)}`);
  const banner = document.createElement("div");
  banner.className = "share-banner";
  banner.textContent = link.can_write
    ? t("Shared view for {name} · read and change", { name: link.title })
    : t("Shared view for {name} · read only", { name: link.title });
  header.after(banner);
}

// The menu's order changed in Settings: redraw it.
function drawMenus() {
  const { name, args, query } = route();
  drawNav(nav);
  if (more.isConnected) drawMore(moreMenu);
  markCurrent(nav, name, args, moreMenu);
  drawTabs(tabsNav, name, args, query);
}
window.addEventListener("vibesynergy-nav", drawMenus);

// More (#247): Search, Insight and Settings in a small menu next to the header's buttons.
// A disclosure with links: Escape or a click elsewhere closes it, and focus goes back.
function closeMore({ focus = false } = {}) {
  if (moreMenu.hidden) return;
  moreMenu.hidden = true;
  moreToggle.setAttribute("aria-expanded", "false");
  if (focus) moreToggle.focus();
}
moreToggle.addEventListener("click", () => {
  const open = moreMenu.hidden;
  moreMenu.hidden = !open;
  moreToggle.setAttribute("aria-expanded", String(open));
  // The menu opens on the section that holds the page you are on; the others stay closed.
  if (open) for (const group of moreMenu.querySelectorAll("details.more-group")) group.open = Boolean(group.querySelector('a[aria-current="page"]'));
});
document.addEventListener("click", (event) => {
  if (!event.target.closest(".more") || event.target.closest(".more-menu a")) closeMore();
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && !moreMenu.hidden) closeMore({ focus: more.contains(document.activeElement) });
});
more.addEventListener("focusout", (event) => {
  if (event.relatedTarget && !more.contains(event.relatedTarget)) closeMore();
});

// Pages that count as another page for a share link.
const SAME_PAGE = { activity: "activities", history: "history", data: "data", sources: "sources" };
// Older share links name Training or Training plan; both open Planning & progress.
const PLANNING_SHARES = ["planning", "training", "plan"];

/** Map the current hash route to the share-link page id (after redirects). */
function routeSharePage(name, args = []) {
  if (name === "settings" && (args[0] === "data" || args[0] === "sources")) {
    const sub = args[0] === "sources" ? "sources" : args[1] || "sources";
    if (sub === "sync") return "data";
    if (sub === "history") return "history";
    return "sources";
  }
  if (name === "data" || name === "history" || name === "sources") return name;
  // The knowledge base (#331) is what the old Coach → Knowledge page was: a link that
  // shares Knowledge or the Coach opens it.
  if (name === "kb") return "kb";
  return SAME_PAGE[name] || name;
}

function shareDataEquivalent(page) {
  return (
    sharedPages.has(page)
    || (page === "data" && sharedPages.has("history"))
    || (page === "history" && sharedPages.has("data"))
  );
}

function shareAllows(name, args = []) {
  if (!sharedPages) return true;
  const page = routeSharePage(name, args);
  if (page === "sources") return sharedPages.has("sources");
  if (page === "data" || page === "history") return shareDataEquivalent(page);
  if (page === "settings") return false;
  // Coach shares every tab but memory and settings; Knowledge alone shares that tab.
  if (page === "kb" || page === "knowledge") return ["kb", "knowledge", "coach"].some((id) => sharedPages.has(id));
  if (page === "coach") return sharedPages.has("coach") && !["memory", "settings"].includes(args[0]);
  if (page === "planning") return PLANNING_SHARES.some((id) => sharedPages.has(id));
  // Training → Form → Plan against done is the plan's (#424).
  if (page === "zones" && args[0] === "plan") return PLANNING_SHARES.some((id) => sharedPages.has(id));
  // Training → Form took in the plan's former Training analysis (#247).
  if (page === "zones" && args[0] === "form") return sharedPages.has("zones") || PLANNING_SHARES.some((id) => sharedPages.has(id));
  // Today → Diary (#247) was a section of the start page; a link that shares it opens both.
  if (page === "diary") return sharedPages.has("diary");
  // Health → Complaints took in the diary's complaints (#247).
  if (page === "injuries") return sharedPages.has("injuries") || sharedPages.has("diary");
  // Health → Recovery & sleep (#462) took in the Sleep page.
  if (page === "recovery") return sharedPages.has("recovery") || sharedPages.has("sleep");
  // The start page shows the sections a link allows (its old pages: day, diary, calendar).
  if (page === "dashboard") return startHasContent([...sharedPages], sharedWrite);
  return sharedPages.has(page);
}

function applyRedirects() {
  const raw = location.hash.replace(/^#\/?/, "");
  const [path, search = ""] = raw.split("?");
  const parts = path.split("/").filter(Boolean);
  const name = parts[0] || "dashboard";
  // Settings → Coaching, the AI coach's Tasks and its prompts are Settings → AI coach (#463).
  const coachTarget = coachSettingsRedirect(parts, search, Boolean(sharedPages));
  if (coachTarget) {
    history.replaceState(null, "", `#/${coachTarget}`);
    return true;
  }
  // Settings → You split up: the athlete's values went to Training → Zones &
  // thresholds, time zone and units to Settings → System.
  if (name === "settings" && (parts[1] === "you" || parts[1] === "profile")) {
    history.replaceState(null, "", `#/zones${search ? `?${search}` : ""}`);
    return true;
  }
  // The former Training analysis is part of Training → Form (#247).
  if (name === "planning" && parts[1] === "analysis") {
    history.replaceState(null, "", `#/zones/form${formQuery(search)}`);
    return true;
  }
  // The knowledge base left the Coach (#331): Working method and Knowledge are its tabs now.
  if (name === "coach" && (parts[1] === "methods" || parts[1] === "knowledge")) {
    const target = parts[2] ? `kb/article/${parts[2]}` : parts[1] === "methods" ? "kb/methods" : "kb/changes";
    history.replaceState(null, "", `#/${target}${search ? `?${search}` : ""}`);
    return true;
  }
  if (name === "kb" && parts.length === 1) {
    history.replaceState(null, "", `#/kb/methods${search ? `?${search}` : ""}`);
    return true;
  }
  // A link whose start page would be empty opens on its own content (the diary, the calendar).
  if (parts.length && name === "dashboard" && sharedPages && !shareAllows("dashboard") && START_PAGES.some((id) => sharedPages.has(id))) {
    history.replaceState(null, "", `#/${sharedPages.has("diary") ? "diary" : "schedule"}`);
    return true;
  }
  if (!parts.length || !Object.hasOwn(REDIRECTS, name)) return false;
  if (parts.length > 1 && name !== "day" && name !== "diary" && name !== "knowledge") return false;
  const query = search ? `?${search}` : "";
  history.replaceState(null, "", `#/${REDIRECTS[name](query, parts.slice(1), sharedPages)}`);
  return true;
}

function autoRefreshPage() {
  const { name, args } = route();
  if (name === "settings" && args[0] === "data") {
    const sub = args[1] || "sources";
    if (sub === "sync") return "data";
    if (sub === "history") return "history";
  }
  if (name === "data") return "data";
  if (name === "history") return "history";
  return SAME_PAGE[name] || name;
}

async function render() {
  // A hash navigation can keep the previous page visible while this render awaits data.
  // A heading (or networkidle from the previous navigation) does not mean it is ready.
  delete view.dataset.renderedRoute;
  newReads();
  // Who is looking comes first: a share link changes where an old address leads.
  if (!sharedPages) {
    try {
      applyShare((await meta()).data.share);
    } catch {
      // the page itself reports load errors
    }
  }
  if (applyRedirects()) return render();
  let { name, args, query } = route();
  const id = ++renderId;
  const renderingRoute = location.hash;
  await disposeCharts();
  try {
    const snapshot = await meta();
    noteServerClock(snapshot);
    applyShare(snapshot.data.share);
    if (!offlineRegistered) {
      offlineRegistered = true;
      registerOffline(Boolean(snapshot.data.share));
    }
  } catch {
    // the page itself reports load errors
  }
  // The coach screen (#1045), when this device has it on: only for the bare address.
  if (!sharedPages && !location.hash && coachScreenOn()) {
    history.replaceState(null, "", "#/focus");
    return render();
  }
  if (sharedPages && !location.hash) {
    const first = [...sharedPages][0];
    // A link whose first page moved (Knowledge, the old Training pages) opens where it is now.
    if (["knowledge", "training", "plan"].includes(first)) {
      history.replaceState(null, "", `#/${REDIRECTS[first]("", [], sharedPages)}`);
      return render();
    }
    name = sharedStart([...sharedPages]); // no Today in this view
    if (START_PAGES.includes(first) && name !== "dashboard") {
      history.replaceState(null, "", `#/${name}`);
      return render();
    }
  }
  closeMore();
  markCurrent(nav, name, args, moreMenu);
  drawTabs(tabsNav, name, args, query);
  if (!shareAllows(name, args)) {
    view.innerHTML = `<div class="card empty">${esc(t("This page isn't part of this shared view."))}</div>`;
    document.title = "VibeSynergy";
    return;
  }
  if (id !== renderId) return; // a newer navigation decides what the page looks like
  document.body.classList.toggle("is-focus", name === "focus");
  const searchLink = header.querySelector("a.search-link");
  if (searchLink && name === "search") searchLink.setAttribute("aria-current", "page");
  else if (searchLink) searchLink.removeAttribute("aria-current");
  const inboxLink = header.querySelector("a.inbox-link:not(.search-link)");
  if (inboxLink) {
    if (name === "inbox") inboxLink.setAttribute("aria-current", "page");
    else inboxLink.removeAttribute("aria-current");
  }
  const gear = header.querySelector("a.gear");
  if (gear && settingsRoute(name, args)) gear.setAttribute("aria-current", "page");
  else if (gear) gear.removeAttribute("aria-current");
  const loader = PAGE_LOADERS[name];
  if (!loader) {
    view.innerHTML = `<h1>${esc(t("Page not found"))}</h1><div class="card empty">${esc(t("This address does not lead to a page."))} <a href="#/dashboard">${esc(t("Go to the Dashboard"))}</a></div>`;
    document.title = "VibeSynergy";
    return;
  }
  const again = view.dataset.page === name; // a reload of the same page: keep what's shown until the new one is ready
  view.dataset.page = name;
  if (!again) {
    hideNews(); // the "What changed" card stays until you go to another page (#140)
    view.innerHTML = `<div class="loading">${esc(t("Loading…"))}</div>`;
    // Another page opens at its top, not where the last one was scrolled (#44).
    if (!refreshing) window.scrollTo(0, 0);
  }
  let rendered = false;
  try {
    const page = await loader();
    if (id !== renderId) return;
    if (CHART_PAGES.has(name)) chartsLoaded = true;
    const m = await meta();
    noteServerClock(m);
    setLocalisation(m?.data?.localisation);
    // The page is drawn anew: no form in it has input yet (#266). An item sheet still open
    // closes; its unsaved input stays in this tab and the page offers it back.
    markClean();
    for (const sheet of document.querySelectorAll("dialog.item-sheet[open]")) sheet.close();
    await openPartsLoaded;
    // A newer navigation started while this one was loading: drop this one.
    if (id !== renderId) return;
    startScreen(view, { name, args, query });
    if (name === "settings" && args[0] === "sources") {
      await page.render(view, { args: ["data", "sources"], query, meta: m, stale: () => id !== renderId });
    } else {
      await page.render(view, { args, query, meta: m, stale: () => id !== renderId });
    }
    rendered = true;
  } catch (error) {
    if (id !== renderId) return;
    const noConnection = await connectionLost(error);
    if (id !== renderId) return;
    if (!noConnection && reloadAfterDeploy(error)) return;
    // What the page showed stays when a refresh fails; a page that did not open yet says why.
    const kept = again && !view.querySelector(".loading") && !view.querySelector("[data-no-connection]");
    if (noConnection && !kept) {
      showNoConnection(view, render);
    } else if (kept) {
      let failure = view.querySelector("[data-auto-refresh-error]");
      if (!failure) {
        failure = document.createElement("p");
        failure.dataset.autoRefreshError = "";
        failure.className = "notice error";
        failure.setAttribute("role", "alert");
        view.prepend(failure);
      }
      failure.textContent = t("Refresh failed: {error}. The previous result is still shown.", { error: error.message });
    } else {
      view.innerHTML = `<div class="notice error" role="alert">${esc(t("Could not load this page: {error}", { error: error.message }))}</div>`;
    }
  }
  if (id !== renderId) return;
  // Before the sections you had open come back: in All open they must not close each other.
  if (rendered) {
    syncCompact();
    screenDrawn(view);
  }
  if (rendered && !loadedOnce) {
    // The first page of this load: when the browser threw the tab away while you were in
    // another app, you get back the sections you had open and where you were (#340).
    const kept = takeView();
    if (kept) {
      reopen(view, kept.open);
      restoreScroll(kept.y);
    }
    const quick = restoreTyped(view);
    if (quick) openQuickAdd(quick);
  }
  if (rendered) loadedOnce = true;
  if (rendered) {
    renderedAt = Date.now();
    // The header says when the data is from (the newest sync), not when the page was drawn (#271).
    const { newest, stale } = dataFreshness((await meta().catch(() => null))?.meta?.freshness, renderedAt);
    pageRefresh.stamp({
      data: newest ? timeOfDay(newest, serverZone) : "",
      drawn: timeOfDay(new Date(renderedAt).toISOString(), serverZone),
      stale,
    });
  }
  if (!again) document.getElementById("route-status").textContent = view.querySelector("h1")?.textContent || document.title;
  // After a release: "What changed in version …" once, above the first page (#140).
  if (rendered && !newsAsked && !sharedPages && name !== "focus") {
    newsAsked = true;
    showNews(view);
  }
  footer();
  alertBanner();
  // Include the query string: Week, Month and Overview all have the same page name and
  // heading, but different rows. Only the latest successful render can publish readiness.
  if (rendered && id === renderId && location.hash === renderingRoute) {
    view.dataset.renderedRoute = renderingRoute;
  }
}

// Alerts routed to the portal: a banner under the header with what's open and the events of
// the last day. Each can be dismissed (remembered on this device). A notice also goes away by
// itself; it stays under the bell until it is read.
const DISMISSED = "vibesynergy-dismissed-alerts";
const DISMISS_MS = 24 * 3600 * 1000;
// These stay until the problem is solved: no close button, and opening one does not hide it.
const STAYS = new Set(["garmin_delivery"]);
const SHOWN_SECONDS = 15; // how long a notice stays at the top while the page is in view

function dismissedKeys() {
  try {
    const raw = JSON.parse(localStorage.getItem(DISMISSED) || "[]");
    const now = Date.now();
    const keys = new Set();
    for (const entry of raw) {
      if (typeof entry === "string") keys.add(entry);
      else if (entry?.key && now - entry.at < DISMISS_MS) keys.add(entry.key);
    }
    return keys;
  } catch {
    return new Set();
  }
}

function dismiss(key) {
  // Tell the server too: an alert he dismissed and that ends later is not news (#224).
  post("alerts/dismiss", { key: key.split("#")[0] }).catch(() => {});
  rememberDismiss(key);
}

function rememberDismiss(key) {
  try {
    const raw = JSON.parse(localStorage.getItem(DISMISSED) || "[]");
    const kept = raw.filter((entry) => (typeof entry === "string" ? entry : entry?.key) !== key);
    kept.push({ key, at: Date.now() });
    localStorage.setItem(DISMISSED, JSON.stringify(kept.slice(-200)));
  } catch {
    // private window: dismissed until the next check
  }
}

// A notice that has versions (the day's advice, #108) is dismissed per version: a new version
// is news again, so an older dismissal does not hide it.
function dismissKey(alert) {
  return alert.version ? `${alert.key}#${alert.version}` : alert.key;
}

function jobChipLabel(alert) {
  if (alert.link?.includes("calendar")) {
    return t("Calendar sync problem · Fix");
  }
  return t("Sync problem · Fix");
}

// A click on × or on the notice's own link hides that notice (once a notice is clicked it may
// go away by itself). The link still opens its page.
function onAlertClick(event) {
  const target = event.target.closest("[data-dismiss], a[href]");
  if (!target) return;
  const item = target.closest(".header-sync-chip, .alert-item");
  const key = target.dataset.dismiss || item?.querySelector("[data-dismiss]")?.dataset.dismiss;
  if (!key) return;
  dismiss(key);
  if (target.dataset.dismiss) return void alertBanner(); // closed, not read: the bell keeps it
  const read = item.dataset.alert ? post("inbox/seen", { key: item.dataset.alert }).catch(() => {}) : null;
  setTimeout(() => Promise.resolve(read).then(alertBanner), 0); // let the link navigate first
}

// The notices at the top now, and for how many seconds each was in view. After a while they
// all go, also the ones that did not fit: they are news once, and the bell has them.
let passing = [];
const shownFor = new Map();
setInterval(() => {
  const box = header.querySelector(".header-warn-notices");
  if (!box || !passing.length || document.hidden || box.matches(":hover") || box.contains(document.activeElement)) return;
  let over = false;
  for (const { dataset } of box.querySelectorAll("[data-dismiss]")) {
    const seconds = (shownFor.get(dataset.dismiss) || 0) + 1;
    shownFor.set(dataset.dismiss, seconds);
    if (seconds >= SHOWN_SECONDS) over = true;
  }
  if (!over) return;
  passing.forEach((key) => {
    shownFor.delete(key);
    rememberDismiss(key);
  });
  alertBanner();
}, 1000);

// The number next to the bell: proposals that wait on you, and the notices you have not read
// under Waiting for you.
function drawBell(waiting) {
  const link = header.querySelector("a.inbox-link:not(.search-link)");
  const badge = link?.querySelector("[data-inbox-count]");
  if (!badge) return;
  badge.hidden = !waiting;
  badge.textContent = waiting > 99 ? "99+" : String(waiting);
  const text = waiting ? t("Waiting for you: {n}", { n: waiting }) : t("Waiting for you");
  link.setAttribute("aria-label", text);
  link.setAttribute("title", text);
}

let bannerAsked = 0;
async function alertBanner() {
  if (sharedPages) return;
  const asked = ++bannerAsked;
  const [alerts, inbox] = await Promise.all(["alerts", "inbox/count"].map((path) => get(path).catch(() => null)));
  if (asked !== bannerAsked) return; // a newer answer is on its way
  const marks = inbox?.data;
  if (marks) drawBell(marks.count + marks.unread + listedAlerts(alerts?.data, marks).filter((a) => a.unread).length);
  if (!alerts) return;
  const { data } = alerts;
  const gone = dismissedKeys();
  const dayAgo = Date.now() - 24 * 3600 * 1000;
  const items = [
    ...data.open.filter((a) => a.level !== "info"),
    ...data.recent.filter((e) => Date.parse(e.at) > dayAgo),
  ].filter(
    (a) => (STAYS.has(a.kind) || !gone.has(dismissKey(a))) && !String(a.key).startsWith("daily:") && a.kind !== "daily_coach",
  );
  const jobItems = items.filter((a) => a.kind === "job");
  // A changed daily advice is news worth a notice too, whatever its level (#90).
  // What was read, here or on another device, does not come up again.
  const warnNotices = items.filter((a) => a.kind !== "job" && (a.level === "warn" || a.kind === "advice"))
    .filter((a) => STAYS.has(a.kind) || isUnread({ key: alertKey(a), at: a.since || a.at }, marks))
    .sort((a, b) => STAYS.has(b.kind) - STAYS.has(a.kind));
  passing = warnNotices.filter((a) => !STAYS.has(a.kind)).map(dismissKey);
  const bannerItems = items.filter((a) => a.kind !== "job" && a.level === "stop");
  let chips = header.querySelector(".header-sync-chips");
  if (!jobItems.length) chips?.remove();
  else {
    if (!chips) {
      chips = document.createElement("div");
      chips.className = "header-sync-chips";
      chips.setAttribute("role", "status");
      chips.setAttribute("aria-live", "polite");
      header.querySelector(".brand")?.after(chips);
      chips.addEventListener("click", onAlertClick);
    }
    chips.innerHTML = jobItems
      .slice(0, 2)
      .map(
        (a) => `<span class="header-sync-chip warn">
          <a href="${esc(a.link || "#/settings/data/sources")}">${esc(jobChipLabel(a))}</a>
          <button type="button" class="btn small" data-dismiss="${esc(dismissKey(a))}" aria-label="${esc(t("Dismiss"))}">×</button>
        </span>`,
      )
      .join("");
  }
  let notices = header.querySelector(".header-warn-notices");
  if (!warnNotices.length) notices?.remove();
  else {
    if (!notices) {
      notices = document.createElement("div");
      notices.className = "header-warn-notices";
      notices.setAttribute("role", "status");
      notices.setAttribute("aria-live", "polite");
      (chips || header.querySelector(".brand"))?.after(notices);
      notices.addEventListener("click", onAlertClick);
    }
    notices.innerHTML = warnNotices
      .slice(0, 2)
      .map(
        // A daily advice (#147): one or two lines the server makes from the entry it points
        // to ("Advice for today updated at 13:48, after your workout: …"), then "View".
        (a) => `<span class="header-sync-chip warn" data-alert="${esc(alertKey(a))}"${a.kind === "advice" ? ` data-advice-notice="${esc(a.state || "")}"` : ""}>
          ${a.kind === "advice" && a.link
            ? `<span>${esc(a.text)}</span> · <a href="${esc(a.link)}">${esc(t("View"))}</a>`
            : a.link ? `<a href="${esc(a.link)}">${esc(a.text)}</a>` : `<span>${esc(a.text)}</span>`}
          ${STAYS.has(a.kind) ? "" : `<button type="button" class="btn small" data-dismiss="${esc(dismissKey(a))}" aria-label="${esc(t("Dismiss"))}">×</button>`}
        </span>`,
      )
      .join("");
  }
  let banner = document.querySelector(".alert-banner");
  if (!bannerItems.length) {
    banner?.remove();
    return;
  }
  if (!banner) {
    banner = document.createElement("div");
    banner.className = "alert-banner";
    banner.setAttribute("role", "alert");
    header.after(banner);
    banner.addEventListener("click", onAlertClick);
  }
  banner.innerHTML = bannerItems
    .slice(0, 3)
    .map(
      (a) => `<div class="alert-item ${esc(a.level)}"><div>${a.link ? `<a href="${esc(a.link)}">${esc(a.text)}</a>` : esc(a.text)}</div>
        <button type="button" class="btn small" data-dismiss="${esc(dismissKey(a))}" aria-label="${esc(t("Dismiss"))}">×</button></div>`,
    )
    .join("");
}
window.addEventListener("vibesynergy-alerts", alertBanner);

async function footer() {
  try {
    // The running version links to Settings → System → About this version. When the page
    // the data was last synced is said once, in "Data from … · Refresh" under the header (#266, #247).
    const info = await get("about").then((reply) => reply.data).catch(() => null);
    document.getElementById("foot").innerHTML =
      // the old Sources and Settings links had no use here; who made it,
      // the licence and how to reach us do.
      `${info ? `<p>${versionLinkHtml(info)}</p>` : ""}` +
      `<p>© 2026 VibeSynergy · ${esc(t("Open source under the MIT licence"))} · <a href="mailto:info@vibesynergy.nl">info@vibesynergy.nl</a> · <a href="https://megavibe.nl" rel="noopener noreferrer" data-part-of-brand><img src="static/brand/megavibe-mark.svg" alt="" width="18" height="18"> ${esc(t("Part of MegaVibe"))}</a></p>`;
  } catch {
    // the page itself reports load errors
  }
}

// Theme: follow the system unless switched under Settings → System; the choice is
// remembered on this device.
applyTheme(storedTheme());
applyPalette(storedPalette());
window.addEventListener("vibesynergy-theme", render);
// The system switching to dark is not your doing: a page with unsaved input keeps it (#266).
window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
  if (!holdsInput(view)) render();
});
watchEdits(view);

// Pages that show data reload by themselves while open (Settings → System; default
// every 5 minutes), unless the page is hidden, you are typing in it or a form in it has
// unsaved input (#266). Pages with forms never do (refresh_policy.js).
const REFRESH_POLL_MS = 15_000;
let refreshMin = 5;
let renderedAt = Date.now();
let loadedOnce = false; // the first page of this load is drawn
let serverToday = "";
let serverZone = "Europe/Amsterdam";

function noteServerClock(snapshot) {
  if (!snapshot?.data?.today) return;
  serverToday = snapshot.data.today;
  if (snapshot.meta?.timezone) serverZone = snapshot.meta.timezone;
}

function dayChanged(now = new Date()) {
  if (!serverToday) return false;
  try {
    return calendarDay(serverZone, now) !== serverToday;
  } catch {
    return false;
  }
}

async function loadRefresh() {
  try {
    const prefs = (await loadAllPrefs()).data;
    refreshMin = prefs.refresh_min ?? 5;
  } catch {
    // shared view: the default
  }
  setMetaMaxAge(refreshMin ? Math.min(5 * 60_000, refreshMin * 60_000) : 5 * 60_000);
}
window.addEventListener("vibesynergy-prefs", loadRefresh);
let refreshing = false;
async function refreshPage() {
  if (refreshing) return;
  const changedDay = dayChanged();
  if (!shouldAutoRefresh({
    now: Date.now(),
    renderedAt,
    refreshMin,
    hidden: document.hidden,
    pageAllowed: autoRefreshAllowed(autoRefreshPage(), route().args),
    dayChanged: changedDay,
    dirty: holdsInput(view),
    pollMs: REFRESH_POLL_MS,
  })) return;
  const active = document.activeElement;
  if (active && active !== document.body && view.contains(active) && active.matches("input, textarea, select")) return;
  if (!moreMenu.hidden) return;
  if (changedDay) invalidateMeta();
  await redraw();
}

// Draw the open page again in place, where you were scrolled and with the sections you had
// open (#340).
async function redraw() {
  const y = window.scrollY;
  const open = openKeys(view);
  refreshing = true;
  try {
    await render();
    reopen(view, open);
    window.scrollTo(0, y);
  } finally {
    refreshing = false;
  }
}

// Refresh by hand, on every page (#266): "Data from 14:05 · Refresh" under the header, with
// a running plan revision's progress in front of it (#267).
const revisionLine = document.createElement("span");
revisionLine.dataset.revisionHeader = "";
mountRevisionStatus(revisionLine, { live: true });
const pageRefresh = mountPageRefresh(header, {
  extra: revisionLine,
  refresh: async () => {
    if (refreshing) return;
    invalidateMeta();
    await redraw();
  },
  dirty: () => holdsInput(view),
  onCompact: (on) => {
    chooseCompact(view, on, syncCompact);
  },
});
// Compact or All open for the open screen (#618): remembered per screen (#960). The
// button shows only where the screen has collapsible parts; parts drawn later (a section
// that loads when opened) follow the mode through the observer.
function syncCompact() {
  const on = compactOn();
  const available = applyCompact(view, on);
  pageRefresh.compact({ available, on });
}
new MutationObserver((changes) => {
  const parts = changes.some(({ addedNodes }) => [...addedNodes].some((node) => node.matches?.("details") || node.querySelector?.("details")));
  if (!parts) return;
  if (!compactOn()) syncCompact();
  applyOpenParts(view);
}).observe(view, { childList: true, subtree: true });
setInterval(refreshPage, REFRESH_POLL_MS);
// Timers are suspended on mobile/background tabs. Catch up as soon as the user returns.
document.addEventListener("visibilitychange", refreshPage);
// Leaving the browser: keep where you are, in case it throws the tab away meanwhile (#340).
// Back in the same page: nothing was lost, so the kept place goes.
document.addEventListener("visibilitychange", () => {
  if (document.hidden) rememberView(view);
  else if (loadedOnce) forgetView();
});
window.addEventListener("pagehide", () => rememberView(view));
// Which sections each screen opens with (#960): what changed on another device meanwhile
// counts from the next page you open.
watchOpenParts(view);
document.addEventListener("visibilitychange", () => {
  if (!document.hidden && !sharedPages) loadOpenParts();
});
window.addEventListener("pageshow", refreshPage);
window.addEventListener("online", refreshPage);

watchBack(); // Back closes an open dialog first
window.addEventListener("hashchange", render);
mountPushOpen();
// Report a bug: in the footer of every page (and under Settings → System).
bindBugReport(document.querySelector(".foot .bug-report"));
window.vibesynergyStarted = true; // read by boot.js
loadRefresh();
// Quick add: say it first from any page (quick_add.js), with a measurement, the morning
// check-in and the calendar types behind plain buttons. A shared view keeps the quick log alone.
const quickDialog = document.querySelector(".quick-dialog");
const chatButton = header.querySelector(".chat-open");
const openChat = () => import("./chat.js").then((chat) => chat.openChat(chatButton), async (error) => {
  if (!(await connectionLost(error))) throw error;
  let line = document.querySelector("[data-chat-offline]");
  if (!line) {
    line = document.createElement("p");
    line.className = "notice warning";
    line.dataset.chatOffline = "";
    line.setAttribute("role", "alert");
    header.after(line);
    setTimeout(() => line.remove(), 10_000);
  }
  line.textContent = t("No connection to the server. Try again when the connection is back.");
});
header.querySelector(".quick-add")?.addEventListener("click", () => openQuickAdd());

// `again`: the form that was open when the login ran out, with what was typed (login_again.js).
async function openQuickAdd(again = null) {
  if (!quickDialog || quickDialog.open) return;
  const body = quickDialog.querySelector("[data-quick-body]");
  body.innerHTML = `<p class="sub" role="status">${esc(t("Loading…"))}</p>`;
  quickDialog.showModal();
  try {
    const [{ mountQuickLog }, info] = await Promise.all([import("./quicklog.js"), meta()]);
    if (info.data.share) {
      const slot = document.createElement("div");
      body.replaceChildren(slot);
      await mountQuickLog(slot, info, () => !quickDialog.open, { variant: "page" });
      if (!slot.isConnected) body.innerHTML = `<p>${esc(t("This shared view can't add to the diary."))}</p>`;
      return;
    }
    const { mountQuickAdd } = await import("./quick_add.js");
    await mountQuickAdd(body, {
      today: info.data.today,
      again,
      opener: header.querySelector(".quick-add"),
      close: () => quickDialog.close(),
      ai: Boolean(info.data.coach_chat),
      checkin: (slot) => mountQuickLog(slot, info, () => !quickDialog.open, { variant: "checkin" }),
      itemSaved: (day) => {
        // The calendar shows the new item, with its notice and Undo.
        const next = new URLSearchParams(location.hash.split("?")[1] || "");
        const onCalendar = location.hash.startsWith("#/schedule");
        if (!onCalendar) location.hash = `#/schedule?view=month&date=${day}&changed=${Date.now()}`;
        else {
          next.set("changed", String(Date.now()));
          location.hash = `#/schedule?${next}`;
        }
      },
    });
  } catch (error) {
    const text = (await connectionLost(error)) ? t("No connection to the server. Try again when the connection is back.") : t(error.message || "This part could not load right now.");
    body.innerHTML = `<p class="notice error" role="alert">${esc(text)}</p>`;
  }
}
quickDialog?.querySelector("[data-quick-close]")?.addEventListener("click", () => quickDialog.close());
quickDialog?.addEventListener("close", () => {
  // What was saved shows on the page you are on after the next refresh of its data.
  window.dispatchEvent(new CustomEvent("vibesynergy-diary-changed"));
});

// The chat with the AI coach (#382): one window over every page, from the header.
function chatWasOpen() {
  try {
    return sessionStorage.getItem("vibesynergy-chat-open") === "1";
  } catch {
    return false;
  }
}
chatButton?.addEventListener("click", openChat);
header.querySelector(".focus-open")?.addEventListener("click", () => {
  keepCoachScreen(true);
  location.hash = "#/focus";
});

// "/" opens Search from anywhere, unless you are typing in a field.
document.addEventListener("keydown", (event) => {
  if (event.key !== "/" || event.ctrlKey || event.metaKey || event.altKey) return;
  const target = event.target;
  if (target.closest?.("input, textarea, select, [contenteditable='true']")) return;
  if (!header.querySelector("a.search-link")) return; // a shared view has no search
  event.preventDefault();
  if (location.hash.startsWith("#/search")) document.querySelector("#search-q")?.focus();
  else location.hash = "#/search";
});

function labelHeader() {
  document.querySelector(".skip-main").textContent = t("Skip to content");
  const label = (selector, text) => {
    const el = header.querySelector(selector);
    if (!el) return;
    el.setAttribute("aria-label", text);
    el.setAttribute("title", text);
  };
  label("a.gear", t("Settings"));
  label("a.inbox-link:not(.search-link)", t("Waiting for you"));
  label("a.search-link", t("Search (/)"));
  label(".quick-add", t("Quick add"));
  label(".chat-open", t("Chat with the AI coach"));
  label(".focus-open", t("Coach screen"));
  const bug = document.querySelector(".foot .bug-report");
  if (bug) {
    bug.textContent = t("Report a bug");
    bug.setAttribute("aria-label", t("Report a bug (opens GitHub)"));
    bug.setAttribute("title", t("Report a bug (opens GitHub)"));
  }
  const quickTitle = document.querySelector("#quick-title");
  if (quickTitle) quickTitle.textContent = t("Quick add");
  const quickClose = document.querySelector("[data-quick-close]");
  if (quickClose) quickClose.textContent = t("Close");
  moreToggle.querySelector(".more-label").textContent = t("More");
  nav.setAttribute("aria-label", t("Main menu"));
}

loadPrefs().then(async (prefs) => {
  const chosen = storedLanguage() || prefs.language || "auto";
  // A colour theme chosen on another device comes along; this device's own choice wins.
  if (!storedPalette() && prefs.palette) persistPalette(prefs.palette);
  await setLanguage(chosen);
  labelHeader();
  pageRefresh.relabel();
  drawNav(nav);
  if (more.isConnected) drawMore(moreMenu);
  // Started by tapping a notification: its page first, not the last one (#262).
  await openPending();
  render();
  checkVersion();
  // The chat was open when the browser put the page away: it opens again (#382).
  if (chatButton?.isConnected && chatWasOpen() && route().name !== "focus") openChat();
});
// The language changed in Settings: everything again.
window.addEventListener("vibesynergy-language", async (event) => {
  await setLanguage(event.detail);
  const notice = document.querySelector(".version-notice");
  if (notice) {
    notice.querySelector("span").textContent = t("New version available");
    notice.querySelector("button").textContent = t("Reload");
  }
  labelHeader();
  pageRefresh.relabel();
  drawNav(nav);
  if (more.isConnected) drawMore(moreMenu);
  render();
});
