// The menu (#247): five homes with their tabs, Insight under More, old addresses redirect.
import assert from "node:assert/strict";

const store = new Map();
globalThis.localStorage = {
  getItem: (key) => (store.has(key) ? store.get(key) : null),
  setItem: (key, value) => store.set(key, String(value)),
};

const { HOMES, INSIGHT, KNOWLEDGE, REDIRECTS, START_PAGES, coachSettingsRedirect, formQuery, layout, limitTo, locate, markCurrent, rememberTab, settingsRoute, titleFor } =
  await import("../src/vibesynergy/portal/static/js/nav.js");

// Five homes, in the approved order, at most five tabs each.
assert.deepEqual(HOMES.map((h) => h.id), ["today", "plan", "training", "health", "coach"]);
const tabs = (id) => HOMES.find((h) => h.id === id).tabs.map((x) => x.label);
assert.deepEqual(tabs("today"), ["Today", "Diary"]);
assert.deepEqual(tabs("plan"), ["Calendar", "Races", "Build a plan", "Progress"]); // Week went (#424)
assert.deepEqual(tabs("training"), ["Activities", "Form", "Performance", "Zones & thresholds", "Workouts", "Routes", "Gear"]);
assert.deepEqual(tabs("health"), ["Recovery & sleep", "Body", "Complaints", "Lab results"]);
assert.deepEqual(tabs("coach"), ["Messages", "Conversations", "Memory", "Log"]);
// Training has a sixth and seventh tab: Workouts (#443) and Routes (#1000), the maintainer's decisions.
for (const home of [...HOMES, INSIGHT]) assert.ok(home.tabs.length <= (home.id === "training" ? 7 : 5), home.id);
assert.deepEqual(INSIGHT.tabs.map((x) => x.href), ["metrics", "correlations", "sql"]);
// Every tab id is unique: a hidden-page preference names one.
const ids = [...HOMES, INSIGHT, KNOWLEDGE].flatMap((h) => h.tabs.map((x) => x.id));
assert.equal(new Set(ids).size, ids.length);

// Where each route sits; the menu name is the page title.
const spot = (name, args = []) => {
  const found = locate(name, args);
  return found && `${found.home}/${found.tab}${found.sub ? `/${found.sub}` : ""}`;
};
assert.equal(spot("dashboard"), "today/dashboard");
assert.equal(spot("dashboard", ["2026-10-30"]), "today/dashboard");
assert.equal(spot("planning"), "plan/schedule"); // the former Week tab opens the calendar (#424)
assert.equal(spot("schedule"), "plan/schedule");
assert.equal(spot("planning", ["events"]), "plan/events");
assert.equal(spot("planning", ["season"]), "plan/events"); // the former Season page redirects (#247)
assert.equal(spot("planning", ["builder"]), "plan/builder");
assert.equal(spot("planning", ["analysis"]), "training/form"); // redirected to Form (#247)
assert.equal(spot("activity", ["123"]), "training/activities");
assert.equal(spot("zones"), "training/zones");
assert.equal(spot("zones", ["form"]), "training/form");
assert.equal(spot("zones", ["plan"]), "plan/progress"); // Plan against done (#424)
assert.equal(spot("zones", ["bests"]), "training/bests");
assert.equal(spot("gear"), "training/gear");
assert.equal(spot("diary"), "today/diary");
assert.equal(spot("injuries"), "health/injuries");
assert.equal(spot("lab"), "health/lab");
assert.equal(spot("sleep"), null); // Sleep is part of Recovery & sleep (#462); its old address redirects
assert.equal(REDIRECTS.sleep("?x=1"), "recovery?x=1&chart=sleep");
assert.equal(spot("coach"), "coach/coach");
assert.equal(spot("coach", ["report", "7"]), "coach/coach");
assert.equal(spot("coach", ["prompts"]), null); // the coach prompts are a row of Settings → AI coach (#463)
assert.deepEqual(KNOWLEDGE.tabs.map((x) => x.href), ["kb/methods", "kb/workouts", "kb/articles", "kb/rules", "kb/sources", "kb/changes"]);
assert.equal(spot("kb", ["rules"]), "kb/kb-rules");
assert.equal(spot("kb", ["articles", "x"]), "kb/kb-articles");
assert.equal(spot("kb", ["search"]), "kb/null");
assert.equal(REDIRECTS.knowledge("?a=1", ["x"]), "kb/article/x?a=1");
assert.equal(REDIRECTS.knowledge(""), "kb/changes");
assert.equal(spot("coach", ["log"]), "coach/log");
assert.equal(spot("coach", ["chats", "3"]), "coach/chats");
assert.equal(spot("coach", ["settings"]), null);
assert.equal(spot("coach", ["tasks"]), null);
assert.equal(spot("sql"), "insight/sql");
assert.equal(spot("settings", ["system"]), null);
assert.equal(spot("inbox"), null);
assert.ok(settingsRoute("coach", ["tasks"]) && settingsRoute("coach", ["settings"]) && settingsRoute("coach", ["prompts", "x"]) && settingsRoute("settings") && !settingsRoute("coach"));
assert.equal(titleFor("planning"), "Calendar");
assert.equal(titleFor("zones", ["plan"]), "Progress");
assert.equal(titleFor("zones", ["bests"]), "Performance");
assert.equal(titleFor("zones", ["form"]), "Form");
assert.equal(titleFor("kb", ["sources"]), "Sources");
assert.equal(titleFor("injuries"), "Complaints");
assert.equal(titleFor("lab"), "Lab results");

// The AI coach's old settings addresses open its one page, on the row they were (#463).
assert.equal(coachSettingsRedirect(["coach", "tasks"], ""), "coach/settings?open=tasks");
assert.equal(coachSettingsRedirect(["coach", "prompts"], "x=1"), "coach/settings?x=1&open=advanced");
assert.equal(coachSettingsRedirect(["settings", "coach"], ""), "coach/settings?open=coach");
assert.equal(coachSettingsRedirect(["coach", "prompts", "morning"], ""), null, "a prompt's own page stays");
assert.equal(coachSettingsRedirect(["coach", "memory"], ""), null, "the free notes stay on Coach as Memory");
assert.equal(coachSettingsRedirect(["coach", "settings"], ""), null);
assert.equal(coachSettingsRedirect(["coach", "tasks"], "", true), null, "a shared view keeps the Tasks list");
assert.equal(coachSettingsRedirect(["coach", "prompts"], "", true), null);

// Old addresses keep working.
assert.equal(REDIRECTS.plan("?week=2026-11-02"), "planning?week=2026-11-02");
// The former Training analysis is part of Training → Form; only its choices that Form
// still has go along.
assert.equal(REDIRECTS.training("?period=last_3m&sport=run"), "zones/form?sport=run");
assert.equal(formQuery("?load=tss&curve=run"), "?load=tss");
assert.equal(formQuery(""), "");
assert.equal(REDIRECTS.today(""), "dashboard");
assert.equal(REDIRECTS.day("", ["2026-10-30"]), "dashboard/2026-10-30");
assert.equal(REDIRECTS.calendar("?view=week"), "schedule?view=week");
// A share link that only has the start page's calendar section keeps it.
assert.equal(REDIRECTS.calendar("?m=sleep.score", [], new Set(["calendar"])), "dashboard?m=sleep.score&section=calendar");
assert.equal(REDIRECTS.calendar("", [], new Set(["calendar", "schedule"])), "schedule");
assert.equal(REDIRECTS.diary, undefined, "Health → Diary is a page of its own");
assert.equal(REDIRECTS.data(""), "settings/data/sync");
assert.equal(REDIRECTS.sources("?x=1"), "settings/data/sources?x=1");
assert.equal(REDIRECTS.history(""), "settings/data/history");
assert.equal(REDIRECTS.knowledge("", ["a"]), "kb/article/a");
assert.ok(START_PAGES.includes("diary") && START_PAGES.includes("calendar"));

// Saved order: homes and tabs move, hidden tabs are flagged; the menu before #247 is ignored.
const old = layout({ sections: ["insight", "health", "today"], pages: { health: ["body", "recovery"] }, hidden: ["sql"] });
assert.deepEqual(old.map((g) => g.id), ["today", "plan", "training", "health", "coach", "insight", "kb"]);
assert.ok(old.find((g) => g.id === "insight").tabs.find((x) => x.id === "sql").hidden);
const moved = layout({ homes: ["coach", "today"], tabs: { health: ["injuries", "unknown", "body"] } });
assert.deepEqual(moved.map((g) => g.id), ["coach", "today", "plan", "training", "health", "insight", "kb"]);
assert.deepEqual(moved.find((g) => g.id === "health").tabs.map((x) => x.id), ["injuries", "body", "recovery", "lab"]);

// The bar: the current home is marked, and each home opens on its last tab.
function link(home) {
  const attrs = { href: "" };
  return {
    dataset: { home },
    setAttribute(k, v) { attrs[k] = v; },
    removeAttribute(k) { delete attrs[k]; },
    getAttribute(k) { return attrs[k]; },
  };
}
const links = HOMES.map((h) => link(h.id));
const nav = { querySelectorAll: () => links };
const current = () => links.filter((l) => l.getAttribute("aria-current")).map((l) => `${l.dataset.home}:${l.getAttribute("aria-current")}`);
markCurrent(nav, "dashboard");
assert.deepEqual(current(), ["today:true"]);
markCurrent(nav, "zones", ["form"]);
assert.deepEqual(current(), ["training:true"]);
rememberTab("plan", "events");
markCurrent(nav, "coach", ["settings"]);
assert.deepEqual(current(), []);
assert.equal(links.find((l) => l.dataset.home === "plan").getAttribute("href"), "#/planning/events");
assert.equal(links.find((l) => l.dataset.home === "health").getAttribute("href"), "#/recovery");

// Behind a share link only its pages: Coach without Memory; Training opens on Form when only
// the plan is shared (Form took in its former Training analysis).
limitTo(["planning", "coach"]);
markCurrent(nav, "zones", ["form"]);
assert.equal(links.find((l) => l.dataset.home === "plan").getAttribute("href"), "#/planning/events");
assert.equal(links.find((l) => l.dataset.home === "training").getAttribute("href"), "#/zones/form");

console.log("check_nav: ok");
