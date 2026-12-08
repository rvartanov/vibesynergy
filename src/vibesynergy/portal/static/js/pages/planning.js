// Plan (#247, #424): three tabs. Calendar is pages/schedule.js. Events (#/planning/events):
// the races and events as an accordion (race_events.js) with their own drafts. Build a plan
// (#/planning/builder) is the one plan form (chat_function.js, #417, #433) with the plan
// settings in it; the former settings page (#/planning/builder/settings) goes there. Below
// the form: the open drafts, closed rows for the latest plan revisions with Undo and Comment,
// and the downloads. The former Week tab (#/planning) is gone (#424): its address opens the
// calendar's week view, where the week's text now sits on top; plan against done is
// Training → Form → Plan against done (#/zones/plan). The former Season page (#/planning/season) is
// gone too: its address leads to Events, or with ?revision= to that revision on Build a plan.
// The former Training analysis (#/planning/analysis) is part of Training → Form (#247);
// the shell redirects its address there.
import { summarySpan } from "../accordion.js";
import { get, url } from "../api.js";
import { esc } from "../format.js";
import { language, t } from "../i18n.js";

// A running plan revision (#267): its progress under the tabs (the header's line announces).
function revisionSlot(ctx) {
  return ctx.meta?.data?.share ? "" : `<p data-revision-status hidden></p>`;
}

async function mountRevisionSlot(view) {
  const el = view.querySelector("[data-revision-status]");
  if (!el) return;
  const { mountRevisionStatus } = await import("../revision_status.js");
  mountRevisionStatus(el);
}

export async function render(view, ctx) {
  const { args = [] } = ctx;
  if (args[0] === "builder") return renderBuilder(view, ctx);
  if (args[0] === "events") return renderEvents(view, ctx);
  if (args[0] === "season") return seasonMoved(ctx);
  return weekMoved(ctx);
}

// The former Week tab (#424): its week is the calendar's week view now, with the week's text
// on top. Old links (bookmarks, mail, push, the inbox, `?week=`) open that week there; a
// share link without the calendar opens Events.
function weekMoved(ctx) {
  const week = ctx.query?.get("week") || "";
  const day = /^\d{4}-\d{2}-\d{2}$/.test(week) ? `&date=${week}` : "";
  const shared = ctx.meta?.data?.share;
  const pages = new Set(shared?.pages || []);
  const calendar = !shared || pages.has("schedule");
  location.replace(calendar ? `#/schedule?view=week${day}` : "#/planning/events");
}

// Build a plan (#417, #433): one form on one page. Goal and period, sports, days and time,
// the method and the plan settings (tests and starting point, rhythm and taper, fixed
// moments, preferences, other races) in closed groups (one open at a time, each with a
// summary), a small field for anything to add, and one button (chat_function.js, the same
// form as the plan function in the chat). Without an AI coach the same form makes a concept
// plan the way the builder does. A shared read-only plan shows the builder's own form.
async function renderBuilder(view, ctx) {
  if (ctx.args?.[1] === "settings") {
    location.replace("#/planning/builder"); // the former Plan settings page is part of the form
    return;
  }
  const share = Boolean(ctx.meta?.data?.share);
  const focus = ctx.query?.get("revision") || "";
  document.title = `${t("Build a plan")} · ${t("Plan")} · VibeSynergy`;
  view.innerHTML = `<div class="page-head"><h1 id="plan-builder-title">${t("Build a plan")}</h1></div>
    ${revisionSlot(ctx)}
    ${share ? "<div data-plan-builder>" : '<section class="card fn-request" aria-labelledby="plan-builder-title" data-plan-request>'}<p class="sub" role="status" aria-busy="true">${esc(t("Loading…"))}</p>${share ? "</div>" : "</section>"}
    <div class="plan-builder-more" data-builder-more><div data-plan-changes></div></div>`;
  mountRevisionSlot(view);
  // Below the form (#247, the former Season page): drafts, revisions, downloads.
  const more = mountMore(view, { stale: ctx.stale, share, focus });
  if (share) {
    const { mountBuilder } = await import("../plan_builder.js");
    if (ctx.stale()) return;
    await mountBuilder(view.querySelector("[data-plan-builder]"), ctx.stale);
  } else {
    const { mountRequest } = await import("../chat_function.js");
    if (ctx.stale()) return;
    await mountRequest(view.querySelector("[data-plan-request]"));
  }
  // The page counts as drawn once the form is (a kept scroll place is put back then); the
  // rows below may come a moment later, and a revision the address names gets the focus.
  more.then((changes) => {
    if (!ctx.stale()) changes?.focusRevision();
  }, () => {});
}

// The rows below the form come in top to bottom, each after the one above it has its
// content: what is added then lies below what you see, so a kept scroll place stays put.
async function mountMore(view, { stale, share, focus }) {
  const { mountPlanChanges } = await import("../season_view.js");
  if (stale()) return null;
  const host = view.querySelector("[data-builder-more]");
  const changes = await mountPlanChanges(host.querySelector("[data-plan-changes]"), { stale, readOnly: share, focus });
  if (stale()) return null;
  host.insertAdjacentHTML("beforeend", downloadsHtml(share));
  return changes;
}

// Events (#247): the races and events, each one closed row with its summary, one open at a
// time, and their own drafts. It was part of the former Season page. ?edit=<id> (a link from
// the Calendar) opens that event, or that date of a repeating one (#424).
async function renderEvents(view, ctx) {
  const { stale } = ctx;
  const share = Boolean(ctx.meta?.data?.share);
  document.title = `${t("Events")} · ${t("Plan")} · VibeSynergy`;
  view.innerHTML = `<div class="page-head"><div><h1>${t("Events")}</h1>
      <p class="sub">${esc(t("Your races and the other events your plan takes into account."))}</p></div></div>
    ${revisionSlot(ctx)}
    <section class="card plan-race-events" aria-labelledby="plan-races-title" data-race-events>
      <h2 id="plan-races-title">${t("Races and events")}</h2><p class="sub" role="status" aria-busy="true">${esc(t("Loading…"))}</p></section>`;
  mountRevisionSlot(view);
  const [{ mountRaceEvents }, d] = await Promise.all([
    import("../race_events.js"),
    get("planning").then((r) => r.data, () => null),
  ]);
  if (stale()) return;
  await mountRaceEvents(view.querySelector("[data-race-events]"), { projection: d?.projection, stale, readOnly: share, edit: ctx.query?.get("edit") || null });
}

// The former Season page (#247): its weeks are in Calendar → Overview, its races and events
// on Events, its revisions on Build a plan. Old links (bookmarks, mail, push, the AI coach's
// links, Undo links saved with a change) land where their content is now: a revision on
// Build a plan with that revision open, anything else on Events (the links that pointed here
// were about races and events).
function seasonMoved(ctx) {
  const revision = ctx.query?.get("revision");
  location.replace(revision ? `#/planning/builder?revision=${encodeURIComponent(revision)}` : "#/planning/events");
}

// The season plan as a file (Excel, PDF, CSV, the coach booklet), and where to subscribe to
// it in your own calendar: one closed row below the plan form.
function downloadsHtml(share) {
  const lang = language();
  return `<details class="collapsible card" name="builder-more" data-plan-download>
    <summary><h2 id="season-download-title">${esc(t("Download"))}</h2> ${summarySpan(t("Your season plan as a file to keep or print."))}</summary>
    <p class="actions">
      <a class="btn" href="${esc(url(`plan/export.xlsx?lang=${lang}`))}" download>Excel</a>
      <a class="btn" href="${esc(url(`plan/export.pdf?lang=${lang}`))}" download>PDF</a>
      <a class="btn" href="${esc(url("plan/export.csv"))}" download>CSV</a>
      <a class="btn" href="${esc(url("plan/booklet"))}" target="_blank" rel="noopener">${esc(t("Coach booklet (print)"))}</a>
    </p>
    ${share ? "" : `<p class="sub"><a href="#/settings/sync">${esc(t("Your plan in your own calendar: Settings → Publishing and sync"))}</a></p>`}
  </details>`;
}
