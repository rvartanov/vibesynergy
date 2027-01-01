// Plan (#247, #424): three tabs. Calendar is pages/schedule.js. Races (#/planning/events):
// the races as cards; each opens the item sheet (calendar_item.js). Build a plan
// (#/planning/builder) is the one plan form (chat_function.js, #417, #433) with the plan
// settings in it; the former settings page (#/planning/builder/settings) goes there. Below
// the form: the standing agreements about exercises (standing_agreements.js), the open drafts, closed rows for the latest plan revisions with Undo and Comment,
// and the downloads. The former Week tab (#/planning) is gone (#424): its address opens the
// calendar's week view, where the week's text now sits on top; plan against done is
// Plan → Progress (#/planning/progress; the former #/zones/plan leads there). The former Season page (#/planning/season) is
// gone too: its address leads to Events, or with ?revision= to that revision on Build a plan.
// The former Training analysis (#/planning/analysis) is part of Training → Form (#247);
// the shell redirects its address there.
import { summarySpan } from "../accordion.js";
import { get, post, url } from "../api.js";
import { addDays, esc, isoToday, mondayOf, userDate } from "../format.js";
import { language, t } from "../i18n.js";
import { leftOpen, reopen, returning } from "../view_memory.js";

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
  if (args[0] === "progress") return renderProgress(view, ctx);
  if (args[0] === "season") return seasonMoved(ctx);
  return weekMoved(ctx);
}

// Plan → Progress (#/planning/progress): plan against done as a card per week (this week and
// the three before it, the calendar's bars with the conclusion and a link to the week), then
// the chart per week and phase (plan_done.js). It was Training → Form → Plan against done
// (#424); the calendar keeps the bars only in a closed row at the bottom of a week.
const PROGRESS_WEEKS = 4;

async function renderProgress(view, ctx) {
  const { meta, stale } = ctx;
  document.title = `${t("Progress")} · ${t("Plan")} · VibeSynergy`;
  const today = meta?.data?.today || isoToday();
  const share = meta?.data?.share;
  const calendar = !share || (share.pages || []).includes("schedule");
  const [{ conclusionText }, { planBarsHtml }, { planDoneChart, planDoneHtml }] = await Promise.all([
    import("../week_view.js"),
    import("../plan_bars.js"),
    import("../plan_done.js"),
  ]);
  if (stale()) return;
  const first = mondayOf(today);
  // The week cards read the calendar's data: a link without the calendar shows the chart only.
  const weeks = calendar ? Array.from({ length: PROGRESS_WEEKS }, (_, i) => addDays(first, -7 * i)) : [];
  const name = (start, i) => (i === 0 ? t("This week") : i === 1 ? t("Last week") : t("Week of {date}", { date: userDate(start) }));
  view.innerHTML = `<div class="page-head"><div><h1>${esc(t("Progress"))}</h1><p class="sub">${esc(t("Plan against done per week, and how every week went."))}</p></div></div>
    ${revisionSlot(ctx)}
    <div class="progress-weeks">${weeks.map((start, i) => `<section class="card progress-week" aria-labelledby="progress-${start}" data-progress-week="${start}">
      <h2 id="progress-${start}">${esc(name(start, i))}${i < 2 ? ` <span class="sub">${esc(t("Week of {date}", { date: userDate(start) }))}</span>` : ""}</h2>
      <div data-progress-bars><p class="sub" role="status" aria-busy="true">${esc(t("Loading…"))}</p></div></section>`).join("")}</div>
    <h2 class="progress-all">${esc(t("Per week"))}</h2>
    <div data-plan-done-body><p class="sub" role="status" aria-busy="true">${esc(t("Loading…"))}</p></div>`;
  mountRevisionSlot(view);
  const [reply, ...progress] = await Promise.all([
    get("planning").then((r) => r.data, () => null),
    ...weeks.map((start) => get("schedule/progress", { week: start }).then((r) => r.data, () => null)),
  ]);
  if (stale()) return;
  weeks.forEach((start, i) => {
    const slot = view.querySelector(`[data-progress-week="${start}"] [data-progress-bars]`);
    const bars = planBarsHtml(progress[i], { key: i === 0, label: t("Plan against done, week of {date}", { date: userDate(start) }) });
    const line = bars ? conclusionText(progress[i]) : "";
    const open = calendar ? `<p class="sub"><a href="#/schedule?view=week&date=${start}">${esc(t("Open the week in the calendar"))}</a></p>` : "";
    slot.innerHTML = bars ? `${line ? `<p class="wv-conclusion">${esc(line)}</p>` : ""}${bars}${open}` : `<p class="sub">${esc(t("No plan for this week."))}</p>${open}`;
  });
  const body = view.querySelector("[data-plan-done-body]");
  if (!reply) {
    body.innerHTML = `<p class="notice error" role="alert">${esc(t("This could not be loaded. Try again later."))}</p>`;
    return;
  }
  const start = reply.plan?.weeks?.[0]?.start || "";
  body.innerHTML = planDoneHtml(reply.trend, { starts: start > today ? start : "", share: Boolean(share) });
  planDoneChart(body.querySelector(".planning-trend"), reply.trend);
}

// The former Week tab (#424): its week is the calendar's week view now, with the week's text
// on top. Old links (bookmarks, mail, push, the inbox, `?week=`) open that week there; a
// share link without the calendar opens Races.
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
// plan the way the builder does. The owner's alone: a shared view goes to Races, which has the
// plan's changes and downloads there.
async function renderBuilder(view, ctx) {
  if (ctx.meta?.data?.share) {
    const revision = ctx.query?.get("revision");
    location.replace(`#/planning/events${revision ? `?revision=${encodeURIComponent(revision)}` : ""}`);
    return;
  }
  if (ctx.args?.[1] === "settings") {
    location.replace("#/planning/builder"); // the former Plan settings page is part of the form
    return;
  }
  const focus = ctx.query?.get("revision") || "";
  document.title = `${t("Build a plan")} · ${t("Plan")} · VibeSynergy`;
  const loading = `<p class="sub" role="status" aria-busy="true">${esc(t("Loading…"))}</p>`;
  // With plan templates switched on (#1189) there is one form for every plan; the former one,
  // for goals without a template and for all settings, waits in a closed row.
  const oneForm = Boolean(ctx.meta?.data?.plan_form);
  const forms = oneForm
    ? `<section class="card plan-form" aria-labelledby="plan-builder-title" data-plan-form>${loading}</section>
    <details class="collapsible card" name="builder-more" data-all-settings><summary><h2>${esc(t("Another goal, or all plan settings"))}</h2> <span class="sub">${esc(t("The form with every choice"))}</span></summary><section class="fn-request" data-plan-request>${loading}</section></details>`
    : `<section class="card fn-request" aria-labelledby="plan-builder-title" data-plan-request>${loading}</section>
    <details class="collapsible card" name="builder-more" data-ready><summary><h2>${esc(t("Choose a ready-made plan"))}</h2> <span class="sub">${esc(t("Without the AI coach"))}</span></summary><div data-ready-body></div></details>`;
  view.innerHTML = `<div class="page-head"><h1 id="plan-builder-title">${t("Build a plan")}</h1></div>
    ${revisionSlot(ctx)}
    ${forms}
    <div data-plan-panel></div><div data-plan-agreements></div>
    <div class="plan-builder-more" data-builder-more><div data-plan-changes></div></div>`;
  mountRevisionSlot(view);
  // The internal review of the plan: several AI models look at it, you decide.
  const panel = view.querySelector("[data-plan-panel]");
  if (panel) {
    import("../plan_panel.js").then(({ mountPanel }) => mountPanel(panel, { stale: ctx.stale, open: Boolean(ctx.query?.get("review")) }));
  }
  // The standing agreements about exercises: your own list, never behind a share link.
  const agreed = view.querySelector("[data-plan-agreements]");
  if (agreed) {
    import("../standing_agreements.js").then(({ mountAgreements }) => mountAgreements(agreed, {
      stale: ctx.stale,
      today: ctx.meta?.data?.today || isoToday(),
      open: Boolean(ctx.query?.get("agreements")),
      changed: () => more.then((changes) => changes?.redraw(), () => {}),
    }));
  }
  // Below the form (#247, the former Season page): drafts, revisions, downloads.
  const more = mountMore(view, { stale: ctx.stale, focus });
  // A ready-made plan (#430): loaded when you open it.
  view.querySelector("[data-ready]")?.addEventListener("toggle", async (event) => {
    const host = event.currentTarget.querySelector("[data-ready-body]");
    if (!event.currentTarget.open || host.firstChild) return;
    const { mountReadyPlans } = await import("../ready_plans.js");
    if (ctx.stale() || host.firstChild) return;
    await mountReadyPlans(host, { today: ctx.meta?.data?.today, changed: () => more.then((changes) => changes?.redraw(), () => {}) });
  });
  if (oneForm) {
    const { mountPlanForm } = await import("../plan_form.js");
    if (ctx.stale()) return;
    // Asked now: the form below is drawn when its row opens, after the page is put back.
    const back = returning();
    const open = leftOpen();
    await mountPlanForm(view.querySelector("[data-plan-form]"), { changed: () => more.then((changes) => changes?.redraw(), () => {}), next: Boolean(ctx.query?.get("next")) });
    if (ctx.stale()) return;
    const all = view.querySelector("[data-all-settings]");
    let asked = false;
    const load = async () => {
      if (!all.open || asked) return;
      asked = true;
      const { mountRequest } = await import("../chat_function.js");
      if (ctx.stale()) return;
      const form = all.querySelector("[data-plan-request]");
      await mountRequest(form, "plan", back);
      reopen(form, open);
    };
    all.addEventListener("toggle", load);
    await load(); // open already: put back after a reload
  }
  if (ctx.query?.get("ready")) {
    const { openReady } = await import("../ready_link.js");
    if (ctx.stale()) return;
    openReady(view);
  }
  if (!oneForm) {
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
async function mountMore(view, { stale, share = false, downloads = true, focus }) {
  const { mountPlanChanges } = await import("../season_view.js");
  if (stale()) return null;
  const host = view.querySelector("[data-builder-more]");
  const changes = await mountPlanChanges(host.querySelector("[data-plan-changes]"), { stale, readOnly: share, focus });
  if (stale()) return null;
  if (downloads) host.insertAdjacentHTML("beforeend", downloadsHtml(share));
  return changes;
}

// Races (#424 phase b, formerly Events): your races only, each one card with its priority,
// date, place or distance and goal time; done races under "Earlier", closed. "+ Race" and a
// tap on a card open the item sheet (calendar_item.js) with Race chosen. Every other event is
// a calendar item in the Calendar. A race draft is listed here too; Edit opens it in the
// sheet. The first read after the update may have turned the fixed moments into repeating
// items: said once, with Undo. ?edit=<id> (an old link) opens that item's sheet.
async function renderEvents(view, ctx) {
  const { stale } = ctx;
  const share = Boolean(ctx.meta?.data?.share);
  document.title = `${t("Races")} · ${t("Plan")} · VibeSynergy`;
  view.innerHTML = `<div class="page-head"><div><h1>${t("Races")}</h1>
      <p class="sub">${esc(t("Your races. Your plan builds up to them."))}</p></div></div>
    ${revisionSlot(ctx)}
    <section class="plan-races-list" aria-label="${esc(t("Races"))}" data-races-tab><p class="sub" role="status" aria-busy="true">${esc(t("Loading…"))}</p></section>
    ${share ? '<div class="plan-builder-more" data-builder-more><div data-plan-changes></div></div>' : ""}`;
  mountRevisionSlot(view);
  const host = view.querySelector("[data-races-tab]");
  const sheet = await import("../calendar_item.js");
  const reload = ctx.reload || (() => {
    location.hash = `#/planning/events?changed=${Date.now()}`;
  });
  const [reply, drafts] = await Promise.all([
    get("races", { past: true }),
    share ? [] : import("../plan_preview.js").then((m) => m.loadDrafts()).catch(() => []),
  ]);
  if (stale()) return;
  const data = reply.data;
  const races = data.items.filter((i) => i.kind === "race");
  const coming = races.filter((r) => r.date >= data.today);
  const earlier = races.filter((r) => r.date < data.today).reverse();
  const raceDrafts = drafts.filter((d) => d.kind === "race");
  const card = (r) => `<li><button class="card race-card" type="button" data-race-open="${esc(r.id)}"${share ? " disabled" : ""}>
      <span class="race-letter" data-priority="${esc(r.priority || "")}" aria-hidden="true">${esc(r.priority || "–")}</span>
      <span class="race-what"><b>${esc(r.name)}</b><span class="sub">${esc(sheet.raceLine(r))}</span>
      <span class="visually-hidden">${esc(r.priority ? t("{letter} race", { letter: r.priority }) : t("No priority"))}</span></span>
      <span class="race-chev" aria-hidden="true">›</span></button></li>`;
  const { draftsHtml, bindDrafts } = await import("../plan_preview.js");
  host.innerHTML = `${share ? "" : `<p class="actions"><button class="btn primary race-add" type="button" data-race-new>${esc(t("+ Race"))}</button></p>`}
    <p class="sub" data-item-notice role="status" aria-live="polite"></p>
    ${coming.length ? `<ul class="plain race-cards">${coming.map(card).join("")}</ul>` : `<p class="empty">${esc(t("No races yet. Add one; your plan then builds up to it."))}</p>`}
    ${earlier.length ? `<details class="collapsible card" name="races-more"><summary><h2>${esc(t("Earlier"))}</h2> ${summarySpan(t("{n} races", { n: earlier.length }))}</summary><ul class="plain race-cards">${earlier.map(card).join("")}</ul></details>` : ""}
    ${share ? "" : `<div data-race-drafts>${draftsHtml(raceDrafts)}</div>`}`;
  const notice = host.querySelector("[data-item-notice]");
  if (data.converted && !share) {
    const names = [...(data.converted.made || []), ...(data.converted.linked || [])].map((e) => e.name).join(", ");
    sheet.setNotice(`${esc(t("Your fixed moments are now repeating items in your calendar: {names}.", { names }))} <button class="btn small" type="button" data-fixed-undo>${esc(t("Undo"))}</button>`);
  }
  sheet.mountNotice(notice, { reload });
  if (share) {
    // Build a plan is not in a shared view: what its page has for a reader is here. Only
    // "Planning" shares the files; the older Training links do not.
    const downloads = (ctx.meta.data.share.pages || []).includes("planning");
    const changes = await mountMore(view, { stale, share, downloads, focus: ctx.query?.get("revision") || "" });
    if (!stale()) changes?.focusRevision();
    return;
  }
  sheet.offerKeptItem(host, { done: reload, before: notice });
  const open = (options) => sheet.openItemSheet({ ...options, done: reload });
  host.addEventListener("click", async (event) => {
    const button = event.target.closest("button");
    if (!button) return;
    if (button.matches("[data-race-new]")) await open({ race: true, fixedType: true, opener: button });
    else if (button.dataset.raceOpen) await open({ id: button.dataset.raceOpen, opener: button });
    else if (button.matches("[data-fixed-undo]")) {
      try {
        await post("races/fixed-moments/undo", {});
        sheet.setNotice(esc(t("Undone: the events made from your fixed moments are gone.")));
      } catch {
        sheet.setNotice(esc(t("Could not save.")));
      }
      reload();
    }
  });
  bindDrafts(host, {
    drafts: () => raceDrafts,
    onEdit: (draft, button) => open({ id: draft.edit?.id || null, race: true, fixedType: true, draft: { id: draft.id, raceId: draft.edit?.id, values: draft.edit?.values || {} }, opener: button }),
    after: async (text) => {
      sheet.setNotice(esc(text));
      reload();
    },
  });
  const edit = ctx.query?.get("edit");
  if (edit) await open({ id: edit, opener: null });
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
