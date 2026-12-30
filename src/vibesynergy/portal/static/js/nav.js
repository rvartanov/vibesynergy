// The menu (#247): five homes, Today · Plan · Training · Health · Coach, each with its tabs,
// and a More menu with Search, Insight and Settings. The homes sit in the header on a laptop
// and in a bar at the bottom of a phone (one element, placed by CSS). The open home's tabs are
// one row under the header, drawn here by the shell, so every page in a home shows the same
// tabs and the tab name is the page's title. A home opens on the tab you were last on
// (remembered on this device). The order of the homes and of their tabs, and which tabs are
// hidden, are kept on the server (api/prefs), the same on the phone and the laptop. Routes
// don't change: #/sleep still opens Sleep, wherever it sits in the menu; moved pages redirect.
import { post, prefs as loadAllPrefs } from "./api.js";
import { esc, isoDay } from "./format.js";
import { N, t } from "./i18n.js";

// Share-link pages that open Planning & progress (older links name Training or Training plan).
const PLANNING_SHARES = ["planning", "training", "plan"];
// Share-link pages that are now sections of the start page.
export const START_PAGES = ["dashboard", "today", "day", "diary", "calendar"];

/** Whether the start page has something to show behind a share link with these `pages`. The
 * diary has its own page; the start page only adds the check-in, for a link that may write.
 * The races and events of a "calendar" link are there unless the link has the full calendar. */
export function startHasContent(pages, canWrite = false) {
  const has = (id) => pages.includes(id);
  return has("dashboard") || has("today") || has("day") || (has("calendar") && !has("schedule")) || (has("diary") && canWrite);
}

/** The page a share link opens on: its own content, never an empty start page. */
export function sharedStart(pages) {
  const first = pages[0];
  if (!START_PAGES.includes(first)) return first;
  if (["dashboard", "today", "day"].some((id) => pages.includes(id))) return "dashboard";
  if (first === "diary") return "diary";
  return pages.includes("schedule") ? "schedule" : "dashboard";
}

/* A tab: `id` (also what a hidden-page preference names), its label (= the page's h1), the
 * route it opens, the share-link pages that show it (none: only the owner) and optional
 * `subs`, a second row of pages that belong to the tab. */
const tab = (id, label, href, shares = [href.split("/")[0]], subs = null) => ({ id, label, href, shares, subs });

export const HOMES = [
  { id: "today", label: N("Today"), tabs: [tab("dashboard", N("Today"), "dashboard"), tab("diary", N("Diary"), "diary")] },
  {
    id: "plan",
    label: N("Plan"),
    tabs: [
      // The Week tab went (#424): its week is the calendar's week view. Events became Races
      // (#424 phase b): every other event is a calendar item in the Calendar.
      tab("schedule", N("Calendar"), "schedule"),
      tab("events", N("Races"), "planning/events", PLANNING_SHARES),
      // Building a plan is the owner's: no share link reads what the form needs.
      tab("builder", N("Build a plan"), "planning/builder", []),
      // Progress: plan against done as a card per week and the chart per week; it was
      // Training → Form → Plan against done (#424).
      tab("progress", N("Progress"), "planning/progress", PLANNING_SHARES),
    ],
  },
  {
    id: "training",
    label: N("Training"),
    tabs: [
      tab("activities", N("Activities"), "activities"),
      // Form took in the former Training analysis (volume, time in zones; #247), so a link
      // that shares the plan or the old Training page sees it too.
      tab("form", N("Form"), "zones/form", ["zones", ...PLANNING_SHARES]),
      tab("bests", N("Performance"), "zones/bests", ["zones"]),
      tab("zones", N("Zones & thresholds"), "zones"),
      // The workout library (#443): shipped workouts and your own, per sport.
      tab("workouts", N("Workouts"), "workouts"),
      // Routes (#1000) hold places: only the owner sees them, no share link.
      tab("routes", N("Routes"), "routes", []),
      tab("gear", N("Gear"), "gear"),
    ],
  },
  {
    id: "health",
    label: N("Health"),
    tabs: [
      // Recovery and Sleep are one page (#462); #/sleep opens it on the Sleep chart.
      tab("recovery", N("Recovery & sleep"), "recovery", ["recovery", "sleep"]),
      tab("body", N("Body"), "body"),
      // The diary's complaints moved here (#247): a link that shares the diary sees them too.
      tab("injuries", N("Complaints"), "injuries", ["injuries", "diary"]),
      // Lab results (#219): health data only the owner sees; no share link shows them.
      tab("lab", N("Lab results"), "lab", []),
    ],
  },
  {
    id: "coach",
    label: N("Coach"),
    tabs: [
      tab("coach", N("Messages"), "coach"),
      // Extra conversations with the AI coach next to the main chat (#382 step 3c).
      tab("chats", N("Conversations"), "coach/chats", []),
      tab("memory", N("Memory"), "coach/memory", []),
      tab("log", N("Log"), "coach/log"),
    ],
  },
];

// Insight lives in the More menu; its pages share one tab row like a home.
export const INSIGHT = {
  id: "insight",
  label: N("Insight"),
  tabs: [tab("metrics", N("Metrics"), "metrics"), tab("correlations", N("Correlations"), "correlations"), tab("sql", N("SQL"), "sql")],
};

// The knowledge base (#331): a wiki with its own tab row, in the More menu like Insight.
// Its tab ids start with kb- so they never meet a home's tab id in the hidden-pages list.
const kbTab = (id, label) => tab(`kb-${id}`, label, `kb/${id}`, ["kb", "knowledge", "coach"]);
export const KNOWLEDGE = {
  id: "kb",
  label: N("Knowledge base"),
  tabs: [
    kbTab("methods", N("Methods")),
    kbTab("workouts", N("Workouts")),
    kbTab("articles", N("Articles")),
    kbTab("rules", N("Rules")),
    kbTab("sources", N("Sources")),
    kbTab("changes", N("Changes")),
  ],
};
export const KB_TABS = KNOWLEDGE.tabs.map((x) => x.href.slice(3));

const MORE_GROUPS = [INSIGHT, KNOWLEDGE];
export const GROUPS = [...HOMES, ...MORE_GROUPS];

// One small line icon per home for the phone's bottom bar (hidden from screen readers; the
// name is always shown next to it).
const ICON_PATHS = {
  today: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/>',
  plan: '<rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/>',
  training: '<path d="M22 12h-4l-3 9L9 3l-3 9H2"/>',
  health: '<path d="M19 14c1.49-1.46 3-3.21 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.76 0-3 .5-4.5 2-1.5-1.5-2.74-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4.05 3 5.5l7 7Z"/>',
  coach: '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
};
const icon = (id) =>
  `<svg class="home-icon" viewBox="0 0 24 24" width="22" height="22" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${ICON_PATHS[id] || ""}</svg>`;

/** Top-level hash routes replaced on load (see app.js applyRedirects). `args` are the
 * parts after the name: #/day/2026-10-30 opens that day on the start page. `shared` is the
 * set of pages of a share link (null for the owner). */
export const REDIRECTS = {
  analysis: (query) => `metrics${query}`,
  // The former Training page is part of Training → Form (#247).
  training: (query) => `zones/form${formQuery(query)}`,
  plan: (query) => `planning${query}`,
  today: (query) => `dashboard${query}`,
  // A coming day is the calendar's Day view (#466); Today checks once more with the server's
  // date and sends a coming day there too.
  day: (query, args = []) => {
    if (!args[0]) return `dashboard${query}`;
    return args[0] > isoDay(new Date()) ? `schedule?view=day&date=${args[0]}` : `dashboard/${args[0]}${query}`;
  },
  // The calendar is Plan → Calendar (#247). A share link that only has the start page's
  // calendar section keeps opening that section.
  calendar: (query, _args = [], shared = null) =>
    shared && !shared.has("schedule") ? `dashboard${withSection(query, "calendar")}` : `schedule${query}`,
  sleep: (query) => `recovery${withParam(query, "chart", "sleep")}`,
  data: (query) => `settings/data/sync${query}`,
  sources: (query) => `settings/data/sources${query}`,
  history: (query) => `settings/data/history${query}`,
  // The knowledge base has its own section (#331); article links keep working.
  knowledge: (query, args = []) => (args[0] ? `kb/article/${args[0]}${query}` : `kb/changes${query}`),
};

/**
 * Where an old address of the AI coach's settings goes (#463), or null: Tasks and the coach
 * prompts are rows of Settings → AI coach, and Settings → Coaching is its Your AI coach row. A
 * shared view has no Settings: it keeps the Tasks list and the prompts list. A prompt's own
 * page (`coach/prompts/<slug>`) stays. `parts` is the path split on "/", `search` the query
 * string without "?".
 */
export function coachSettingsRedirect(parts, search = "", shared = false) {
  const params = new URLSearchParams(search);
  const to = (row) => {
    params.set("open", row);
    return `coach/settings?${params}`;
  };
  if (parts[0] === "settings" && parts[1] === "coach") return to("coach");
  if (parts[0] !== "coach" || shared) return null;
  if (parts[1] === "tasks") return to("tasks");
  if (parts[1] === "prompts" && !parts[2]) return to("advanced");
  return null;
}

/** The former Training analysis's address keeps only what Training → Form still offers
 * (sport, load, coaching); its period became the page's range. */
export function formQuery(query) {
  const old = new URLSearchParams(query.replace(/^\?/, ""));
  const params = new URLSearchParams();
  for (const key of ["sport", "load", "include_coaching"]) {
    if (old.has(key)) params.set(key, old.get(key));
  }
  const qs = params.toString();
  return qs ? `?${qs}` : "";
}

function withSection(query, section) {
  return withParam(query, "section", section);
}

function withParam(query, key, value) {
  const params = new URLSearchParams(query.replace(/^\?/, ""));
  params.set(key, value);
  return `?${params}`;
}

/** Where a route sits in the menu: {home, tab, sub} (ids), or null for pages outside the
 * homes (Settings, Search, Waiting for you). */
export function locate(name, args = []) {
  const first = args[0] || "";
  const at = (home, tabId, subHref = null) => ({ home, tab: tabId, sub: subHref });
  switch (name) {
    case "dashboard":
      return at("today", "dashboard");
    case "planning":
      if (first === "events" || first === "season") return at("plan", "events"); // Season moved (#247)
      if (first === "builder") return at("plan", "builder");
      if (first === "progress") return at("plan", "progress");
      if (first === "analysis") return at("training", "form"); // redirected to zones/form
      return at("plan", "schedule"); // the former Week tab opens the calendar's week (#424)
    case "schedule":
      return at("plan", "schedule");
    case "activities":
    case "activity":
      return at("training", "activities");
    case "zones":
      if (first === "form") return at("training", "form");
      if (first === "plan") return at("plan", "progress"); // redirected to planning/progress
      if (first === "bests") return at("training", "bests");
      return at("training", "zones");
    case "gear":
      return at("training", "gear");
    case "routes":
      return at("training", "routes");
    case "workouts":
      return at("training", "workouts");
    case "recovery":
    case "body":
    case "injuries":
    case "lab":
      return at("health", name);
    case "diary":
      return at("today", "diary"); // Today → Diary (#336); #/diary is unchanged
    case "coach":
      if (first === "memory") return at("coach", "memory");
      if (first === "chats") return at("coach", "chats");
      if (first === "log") return at("coach", "log");
      if (first === "tasks" || first === "settings" || first === "prompts") return null; // Settings → AI coach (#463)
      return at("coach", "coach");
    case "kb":
      // Search results and a not yet placed article have no tab of their own.
      return at("kb", KB_TABS.includes(first) ? `kb-${first}` : null);
    case "metrics":
    case "correlations":
    case "sql":
      return at("insight", name);
    default:
      return null;
  }
}

/** The page title for a route: the tab's (or sub-tab's) name, as in the menu. */
export function titleFor(name, args = []) {
  const spot = locate(name, args);
  if (!spot) return "";
  const found = GROUPS.find((g) => g.id === spot.home)?.tabs.find((x) => x.id === spot.tab);
  if (!found) return "";
  const subTab = spot.sub && found.subs?.find((s) => s.href === spot.sub);
  return t((subTab || found).label);
}

let saved = {};
let allowed = null; // behind a share link: only its pages

// All preferences (the menu's, the language, …); {} in a shared view.
export async function loadPrefs() {
  let prefs = {};
  try {
    prefs = (await loadAllPrefs()).data;
  } catch {
    // shared view (no prefs there) or an older server: the defaults
  }
  saved = prefs.nav || {};
  return prefs;
}

export function limitTo(pages) {
  allowed = new Set(pages);
}

/** Whether a share link may show this page (owner: always). */
export function shareShows(shares) {
  return !allowed || shares.some((id) => allowed.has(id));
}

function ordered(items, order, key) {
  const rank = new Map((order || []).map((id, i) => [id, i]));
  return [...items].sort((a, b) => (rank.get(key(a)) ?? 1e3) - (rank.get(key(b)) ?? 1e3));
}

function filterOrder(order, valid) {
  if (!Array.isArray(order)) return null;
  return order.filter((id) => valid.has(id));
}

// The homes (and Insight) in the saved order, each with its tabs in order and a hidden flag.
// Older menu preferences (sections and pages of the menu before #247) are not used.
export function layout(prefs = saved) {
  const hidden = new Set(prefs.hidden || []);
  const homeOrder = filterOrder(prefs.homes, new Set(HOMES.map((h) => h.id)));
  const homes = ordered(HOMES, homeOrder, (h) => h.id);
  return [...homes, ...MORE_GROUPS].map((group) => {
    const tabOrder = filterOrder(prefs.tabs?.[group.id], new Set(group.tabs.map((x) => x.id)));
    return {
      ...group,
      label: t(group.label),
      tabs: ordered(group.tabs, tabOrder, (x) => x.id).map((x) => ({
        ...x,
        label: t(x.label),
        subs: x.subs?.map((s) => ({ ...s, label: t(s.label) })) || null,
        hidden: hidden.has(x.id),
      })),
    };
  });
}

// What the menu shows: hidden tabs left out, and behind a share link only its pages. A tab
// whose own page is not shared opens its first shared sub-page.
function visible() {
  return layout()
    .map((group) => ({
      ...group,
      tabs: group.tabs
        .filter((x) => !x.hidden)
        .map((x) => {
          const subs = x.subs?.filter((s) => shareShows(s.shares)) || null;
          if (shareShows(x.shares)) return { ...x, subs };
          return subs?.length ? { ...x, href: subs[0].href, subs } : null;
        })
        .filter(Boolean),
    }))
    .filter((group) => group.tabs.length);
}

// The tab each home opens on: the last one you were on (this device), else the first.
const LAST_TAB = "vibesynergy-last-tab";
function lastTabs() {
  try {
    const value = JSON.parse(localStorage.getItem(LAST_TAB) || "{}");
    return value && typeof value === "object" ? value : {};
  } catch {
    return {};
  }
}

export function rememberTab(home, tabId) {
  try {
    const value = lastTabs();
    if (value[home] === tabId) return;
    value[home] = tabId;
    localStorage.setItem(LAST_TAB, JSON.stringify(value));
  } catch {
    // private window: every home opens on its first tab
  }
}

function openingTab(group) {
  const last = lastTabs()[group.id];
  return group.tabs.find((x) => x.id === last) || group.tabs[0];
}

/** The five homes: links in the header (laptop) or the bottom bar (phone). */
export function drawNav(nav) {
  nav.innerHTML = `<ul class="home-list">${visible()
    .filter((group) => !MORE_GROUPS.some((g) => g.id === group.id))
    .map((group) => `<li><a class="home-link" href="#/${openingTab(group).href}" data-home="${group.id}">${icon(group.id)}<span>${esc(group.label)}</span></a></li>`)
    .join("")}</ul>`;
}

/** The More menu's links: Search, Insight's and the Knowledge base's pages and Settings. */
export function drawMore(list) {
  const groups = visible().filter((group) => MORE_GROUPS.some((g) => g.id === group.id));
  const link = (href, label, extra = "") => `<li><a href="#/${href}"${extra}>${esc(label)}</a></li>`;
  list.innerHTML = [
    allowed ? "" : link("search", t("Search"), ' data-more="search"'),
    ...groups.map(
      (group) => `<li><details class="more-group" name="more-menu"><summary class="more-heading" id="more-${group.id}">${esc(group.label)}</summary>
          <ul aria-labelledby="more-${group.id}">${group.tabs.map((x) => link(x.href, x.label, ` data-more="${x.id}"`)).join("")}</ul></details></li>`,
    ),
    allowed ? "" : link("settings", t("Settings"), ' data-more="settings"'),
  ].join("");
  return list.querySelector("a") !== null;
}

// The search above the Knowledge base's tab row: one field over the whole wiki (#331).
function searchForm(query) {
  const text = new URLSearchParams(String(query).replace(/^\?/, "")).get("q") || "";
  return `<form data-dirty-key="kb-search" class="kb-search" role="search" aria-label="${esc(t("Search the knowledge base"))}">
    <label class="visually-hidden" for="kb-search-input">${esc(t("Search the knowledge base"))}</label>
    <input class="btn" id="kb-search-input" name="q" type="search" value="${esc(text)}" placeholder="${esc(t("Search the knowledge base"))}" autocomplete="off">
    <button class="btn" type="submit">${esc(t("Search"))}</button>
  </form>`;
}

/** The open home's tabs (one row) and, for a tab with sub-pages, a second row. Empty for a
 * home with one page and for pages outside the homes. */
export function drawTabs(el, name, args = [], query = "") {
  const spot = locate(name, args);
  const group = spot && visible().find((g) => g.id === spot.home);
  const current = group?.tabs.find((x) => x.id === spot.tab);
  if (!group || (!current && spot.home !== KNOWLEDGE.id) || group.tabs.length < 2) {
    el.innerHTML = "";
    el.hidden = true;
    el.removeAttribute("aria-label");
    return;
  }
  el.hidden = false;
  el.setAttribute("aria-label", group.label);
  const subs = current?.subs?.length > 1 ? current.subs : null;
  el.innerHTML = `${spot.home === KNOWLEDGE.id ? searchForm(query) : ""}<ul class="home-tabs-row">${group.tabs
    .map((x) => {
      const here = x.id === spot.tab;
      const mark = here ? (subs && spot.sub !== x.href ? ' aria-current="true"' : ' aria-current="page"') : "";
      return `<li><a href="#/${x.href}" data-tab="${x.id}"${mark}>${esc(x.label)}</a></li>`;
    })
    .join("")}</ul>${subs
    ? `<ul class="home-subtabs" aria-label="${esc(current?.label)}">${subs
      .map((s) => `<li><a href="#/${s.href}"${s.href === spot.sub ? ' aria-current="page"' : ""}>${esc(s.label)}</a></li>`)
      .join("")}</ul>`
    : ""}`;
  el.querySelector("form.kb-search")?.addEventListener("submit", (event) => {
    event.preventDefault();
    const text = new FormData(event.currentTarget).get("q")?.toString().trim();
    if (text) location.hash = `#/kb/search?q=${encodeURIComponent(text)}`;
  });
  // On a phone the row scrolls sideways: keep the open tab in view (without moving the page).
  const row = el.querySelector(".home-tabs-row");
  const open = row?.querySelector("[aria-current]");
  if (row && open && row.scrollWidth > row.clientWidth) {
    const li = open.parentElement;
    row.scrollLeft = Math.max(0, li.offsetLeft - (row.clientWidth - li.offsetWidth) / 2);
  }
  if (!allowed) rememberTab(group.id, spot.tab);
}

// Mark the current home in the bar and the current page in the More menu.
export function markCurrent(nav, name, args = [], more = null) {
  const spot = locate(name, args);
  if (nav) {
    for (const a of nav.querySelectorAll("a[data-home]")) {
      const group = visible().find((g) => g.id === a.dataset.home);
      if (group) a.setAttribute("href", `#/${openingTab(group).href}`);
      if (spot?.home !== a.dataset.home) {
        a.removeAttribute("aria-current");
        continue;
      }
      // The home's own page (Today) is the page; any other tab of it makes it the section.
      a.setAttribute("aria-current", group?.tabs.length === 1 ? "page" : "true");
    }
  }
  if (more) {
    const id = MORE_GROUPS.some((g) => g.id === spot?.home) ? spot.tab : name === "search" ? "search" : settingsRoute(name, args) ? "settings" : "";
    for (const a of more.querySelectorAll("a[data-more]")) {
      if (a.dataset.more === id) a.setAttribute("aria-current", "page");
      else a.removeAttribute("aria-current");
    }
  }
  return spot;
}

/** Pages that belong to Settings (the gear): its own tabs, the data pages and the AI coach's
 * one page (#463; its tasks and prompts are rows of it, a prompt's own page is one of its articles). */
export function settingsRoute(name, args = []) {
  return ["settings", "sources", "data", "history"].includes(name) || (name === "coach" && ["tasks", "settings", "prompts"].includes(args[0]));
}

// Settings card: move homes and tabs up or down, hide tabs. Saved at once.
export function menuEditor(el, onChange) {
  let prefs = structuredClone(saved);
  const draw = () => {
    const groups = layout(prefs);
    const homes = groups.filter((g) => !MORE_GROUPS.some((m) => m.id === g.id));
    el.innerHTML = `
      <h2>${t("Menu")}</h2>
      <p class="sub">${t("The order of the sections and of the pages in them, and which pages show. Kept on this server, so it's the same on every device. Hidden pages still open from their address.")}</p>
      <ol class="menu-editor">${groups
        .map(
          (g) => {
            const hi = homes.indexOf(g);
            return `<li data-section="${g.id}">
            <div class="menu-row"><strong>${esc(g.label)}</strong>${hi < 0 ? "" : moveButtons("home", g.id, hi, homes.length)}</div>
            <ol>${g.tabs
              .map(
                (x, xi) => `<li><div class="menu-row">
                  <label class="check"><input type="checkbox" data-show="${x.id}"${x.hidden ? "" : " checked"}> ${esc(x.label)}</label>
                  ${g.tabs.length > 1 ? moveButtons("tab", x.id, xi, g.tabs.length, g.id) : ""}</div></li>`,
              )
              .join("")}</ol></li>`;
          },
        )
        .join("")}</ol>
      <div class="save-row"><button class="btn" type="button" data-reset>${t("Back to the default menu")}</button><span class="sub" data-status></span></div>`;
  };
  const save = async (next) => {
    const status = el.querySelector("[data-status]");
    try {
      const reply = await post("prefs", { changes: { nav: next } });
      saved = reply.data.nav || {};
      prefs = structuredClone(saved);
      draw();
      onChange();
    } catch (error) {
      if (status) status.textContent = t("Not saved: {error}", { error: error.message });
    }
  };
  el.addEventListener("click", (event) => {
    const move = event.target.closest("button[data-move]");
    if (event.target.closest("[data-reset]")) return save(null);
    if (!move) return;
    const { kind, id, section, move: dir } = move.dataset;
    const groups = layout(prefs);
    const list = kind === "home"
      ? groups.filter((g) => !MORE_GROUPS.some((m) => m.id === g.id)).map((g) => g.id)
      : groups.find((g) => g.id === section).tabs.map((x) => x.id);
    const i = list.indexOf(id);
    const j = i + (dir === "up" ? -1 : 1);
    [list[i], list[j]] = [list[j], list[i]];
    const next = { ...prefs };
    delete next.sections;
    delete next.pages;
    if (kind === "home") next.homes = list;
    else next.tabs = { ...(prefs.tabs || {}), [section]: list };
    save(next);
  });
  el.addEventListener("change", (event) => {
    const box = event.target.closest("input[data-show]");
    if (!box) return;
    const hidden = new Set(prefs.hidden || []);
    if (box.checked) hidden.delete(box.dataset.show);
    else hidden.add(box.dataset.show);
    const next = { ...prefs, hidden: [...hidden] };
    delete next.sections;
    delete next.pages;
    save(next);
  });
  draw();
}

function moveButtons(kind, id, index, count, section = "") {
  const button = (dir, disabled) =>
    `<button class="btn small" type="button" data-move="${dir}" data-kind="${kind}" data-id="${id}" data-section="${section}" aria-label="${dir === "up" ? t("Move up") : t("Move down")}"${disabled ? " disabled" : ""}>${dir === "up" ? "↑" : "↓"}</button>`;
  return `<span class="menu-move">${button("up", index === 0)}${button("down", index === count - 1)}</span>`;
}
