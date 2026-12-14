// The Coach page: Advice (coach notes, the active profile, daily and weekly reviews)
// and the tabs Coach prompts, Memory, Log and Settings.
import { summarySpan } from "../accordion.js";
import { ApiError, get, post } from "../api.js";
import { captureViewState, restoreViewState } from "../refresh_state.js";
import { dayDateTime, esc, longDate, shortDay, sportName, userDateTime } from "../format.js";
import { coachMemory, coachSettings } from "../coach_settings.js";
import { coachHeadHtml, coachShell } from "../coach_tabs.js";
import { coachRunnerSettings } from "../coach_runner_settings.js";
import { bindReplies, repliesHtml } from "../coach_replies.js";
import { bindChangeEntries, changeEntryHtml } from "../change_entry.js";
import {
  dailyKindHtml,
} from "../daily_review.js";
import { N, t } from "../i18n.js";
import { coachTextHtml, isStructured } from "../rich_text.js";
import { entryTone, sessionsHtml, splitCurrent } from "../coach_message.js";
import { continuityHtml, reportHeadHtml, versionsHtml, viewHeadHtml } from "../daily_advice.js";
import { isoToday } from "../period_picker.js";
import { withSportIcon } from "../symbols.js";
import { workoutRefHtml } from "../workout_ref.js";

const COACH_TIMEOUT_MS = 15000;

function sectionLoading() {
  return `<p class="sub" role="status" aria-busy="true">${esc(t("Loading…"))}</p>`;
}

function sectionErrorCard(sectionId) {
  return `<div class="notice error" role="alert">
    <p>${esc(t("This part could not load right now."))}</p>
    <button type="button" class="btn" data-section-retry="${esc(sectionId)}">${t("Try again")}</button>
  </div>`;
}

async function loadSection(el, stale, sectionId, loader, beforeRetry) {
  if (!el?.isConnected) return;
  el.innerHTML = sectionLoading();
  try {
    await loader(el);
  } catch {
    if (!stale() && el.isConnected) {
      el.innerHTML = sectionErrorCard(sectionId);
      el.querySelector("[data-section-retry]")?.addEventListener("click", () => {
        beforeRetry?.();
        loadSection(el, stale, sectionId, loader, beforeRetry);
      });
    }
  }
}
const STYLE_LABELS = {
  language: { auto: N("Follow the question"), en: "English", nl: "Nederlands" },
  detail: { concise: N("Concise"), standard: N("Standard"), detailed: N("Detailed") },
  tone: { direct: N("Direct"), supportive: N("Supportive") },
};

// What the coach reads about you, read-only here; it changes on the Settings tab.
async function profile(el, stale) {
  const { data } = await get("coach", {}, { timeoutMs: COACH_TIMEOUT_MS });
  if (stale() || !el.isConnected) return;
  const p = { ...(data.catalogue?.policy_defaults || {}), ...(data.policy?.active?.payload || {}) };
  const remembered = (data.context?.active?.payload?.constraints || []).filter((entry) => entry.active !== false);
  const style = ["language", "detail", "tone"]
    .map((key) => STYLE_LABELS[key][p[key]])
    .filter(Boolean)
    .map((label) => t(label))
    .join(" · ");
  el.innerHTML = `${style ? `<p>${esc(style)}</p>` : ""}
    ${p.instructions ? `<h3>${t("Notes for your AI coach")}</h3><p class="coach-notes">${esc(p.instructions)}</p>` : ""}
    ${remembered.length ? `<h3>${t("What to remember")}</h3><ul>${remembered.map((entry) => `<li>${esc(entry.text)}</li>`).join("")}</ul>` : ""}
    <p><a href="#/coach/memory">${t("Change this under Memory")}</a></p>`;
}

// Settings tab, everything about the coach in one place: its own settings and running the
// coach on the API (/#133).
async function fillSettings(el, stale) {
  el.innerHTML = `<div data-coach-settings><p class="sub" role="status" aria-busy="true">${esc(t("Loading…"))}</p></div>
    <section class="card" data-coach-runner aria-labelledby="coach-runner-title"><p class="sub" role="status" aria-busy="true">${esc(t("Loading…"))}</p></section>`;
  const settingsEl = el.querySelector("[data-coach-settings]");
  const runnerEl = el.querySelector("[data-coach-runner]");
  // A part that fails says so in its own place and logs the cause; a server message is shown
  // instead of the generic text, so a failure is never silent.
  const failed = (target, error) => {
    console.error("Coach settings part failed to load", error);
    if (!stale() && target.isConnected) {
      const text = error instanceof ApiError && error.message ? error.message : t("This part could not load right now.");
      target.innerHTML = `<div class="notice error" role="alert"><p>${esc(text)}</p></div>`;
    }
  };
  await Promise.all([
    coachSettings(settingsEl, stale).catch((error) => failed(settingsEl, error)),
    coachRunnerSettings(runnerEl, stale).catch((error) => failed(runnerEl, error)),
  ]);
}

// One report with its replies: where the report mail links to.
function fillReport(id) {
  return async (el, stale) => {
    const { data } = await get(`coach/report/${encodeURIComponent(id)}`, {}, { timeoutMs: COACH_TIMEOUT_MS });
    if (stale() || !el.isConnected) return;
    const entry = { ...data.entry, replies: data.replies };
    // A daily advice is "Advice" (#147): its label, when and why this version came, its
    // colour state and its earlier versions; a replaced version says so (#115).
    const advice = data.view || null;
    const title = advice ? t("Advice") : t("Report");
    const head = el.parentElement?.querySelector(".page-head h1");
    if (head) head.textContent = title;
    document.title = `${title} · ${t("Coach")} · VibeSynergy`;
    const top = advice ? reportHeadHtml(advice, data.versions) : "";
    el.innerHTML = `<section class="card coach-section" aria-label="${esc(title)}">${top}<div class="coach-feed">${coachEntryHtml(entry, {}, { head: !advice })}</div>
      <p><a href="#/coach">${esc(t("All messages from your AI coach"))}</a></p></section>`;
    bindReplies(el, () => entry);
  };
}

// The register is generated from the harness and Coach → Settings (#119): the time is the
// task's own (due), the days are its schedule.
const SCHEDULES = { daily: N("Every day"), monthly: N("Every month"), per_activity: N("After each activity"), event: N("When something happens") };
const DAY_NAMES = [N("Monday"), N("Tuesday"), N("Wednesday"), N("Thursday"), N("Friday"), N("Saturday"), N("Sunday")];

function taskWhen(task) {
  const days = task.schedule === "weekly" || task.schedule === "days"
    ? (task.days || []).map((d) => t(DAY_NAMES[d])).join(", ")
    : t(SCHEDULES[task.schedule] || task.schedule);
  const at = task.due ? ` · ${t("at {time}", { time: task.due })}` : "";
  const off = task.on === false ? ` · ${t("Off")}` : "";
  return `${days}${at}${off}`;
}

async function fillTasks(el, stale) {
  const { data } = await get("coach/tasks", {}, { timeoutMs: COACH_TIMEOUT_MS });
  if (stale() || !el.isConnected) return;
  const rows = data.tasks.map((task) => {
    const when = taskWhen(task);
    const last = `${t("Last done")}: ${task.last_run ? userDateTime(task.last_run) : t("Not yet")}`;
    const missing = task.missing.length
      ? `<p class="safety-line">${esc(t("Skipped: {days}", { days: task.missing.map((d) => longDate(d)).join(", ") }))}</p>`
      : "";
    return `<li><h3>${esc(t(task.title))}</h3><p class="sub">${esc(when)} · ${esc(last)}</p>${missing}</li>`;
  });
  el.innerHTML = `<section class="card coach-section" aria-labelledby="coach-tasks-title"><h2 id="coach-tasks-title">${esc(t("Tasks"))}</h2>
    <ul class="kb-list">${rows.join("")}</ul></section>`;
}

async function renderSection(view, stale, tab, intro, fill, heading, share = null) {
  const el = coachShell(view, tab, { intro, heading, share });
  el.innerHTML = `<p class="sub" role="status" aria-busy="true">${esc(t("Loading…"))}</p>`;
  try {
    await fill(el, stale);
  } catch (error) {
    if (!stale() && el.isConnected) {
      el.innerHTML = `<div class="notice error" role="alert"><p>${esc(t(error.message || "This part could not load right now."))}</p>
        <p><a href="#/coach">${esc(t("All messages from your AI coach"))}</a></p></div>`;
    }
  }
}

const SUBPAGES = {
  prompts: async (view, ctx) => (await import("../coach_knowledge.js")).renderPrompts(view, ctx),
  log: async (view, ctx) => (await import("../coach_log.js")).renderLog(view, ctx),
  chats: async (view, ctx) => (await import("../coach_chats.js")).renderChats(view, ctx),
  memory: (view, { stale }) =>
    renderSection(view, stale, "memory", t("What your AI coach keeps about you. It reads this before every piece of advice; only you can change it."), coachMemory),
  // Settings → AI coach → Tasks: every task with its switch, when, model and cost (one place
  // with the model choice). A shared view has no settings: the plain list.
  tasks: (view, { stale, share }) =>
    renderSection(view, stale, "tasks", share ? t("What your AI coach does, when, and when it last did it.") : t("What your AI coach does, when, on which model and what it costs."),
      share ? fillTasks : (el, isStale) => coachRunnerSettings(el, isStale, "tasks"), undefined, share),
  settings: (view, { stale }) => renderSection(view, stale, "settings", "", fillSettings),
  report: (view, { args, stale }) =>
    args[0] ? renderSection(view, stale, "", "", fillReport(args[0]), t("Report")) : render(view, { stale }),
};

// Whether there is no coach at all: none set up (the "Get started" state) and no message
// from one. When either cannot be read, the page shows its usual sections.
async function coachMissing() {
  try {
    // The setup answers at once; the feed is read only when no coach is set up, so the page
    // never waits for the whole feed before it shows anything.
    const setup = await get("setup", {}, { timeoutMs: COACH_TIMEOUT_MS });
    if (setup.data?.steps?.coach !== false) return false;
    const feed = await get("coach/feed", {}, { timeoutMs: COACH_TIMEOUT_MS });
    return !(feed.data?.entries || []).length;
  } catch {
    return false;
  }
}

// A safety warning stands on its own: it is shown with or without a coach.
async function safetyLines() {
  try {
    const { data } = await get("daily-coaching", {}, { timeoutMs: COACH_TIMEOUT_MS });
    const lines = ["morning", "evening"]
      .map((kind) => (data[kind]?.display?.mode === "safety" ? data[kind].display.safety_text : ""))
      .filter(Boolean);
    return [...new Set(lines)];
  } catch {
    return [];
  }
}

export async function render(view, { args = [], query, meta, stale }) {
  const share = meta?.data?.share || null;
  const sub = SUBPAGES[args[0]];
  if (sub) return sub(view, { args: args.slice(1), query, stale, share });
  document.title = `${t("Messages")} · ${t("Coach")} · VibeSynergy`;
  // No coach set up and nothing from one yet: say that once, with the way to set it up,
  // instead of "no advice" in every section. A shared view never asks (settings are the owner's).
  if (!share && (await coachMissing())) {
    if (stale()) return;
    const safety = await safetyLines();
    if (stale()) return;
    view.innerHTML = `${coachHeadHtml("")}
      ${safety.map((line) => `<p class="notice warning">${esc(line)}</p>`).join("")}
      <section class="card empty-state" aria-labelledby="coach-empty-title">
        <h2 id="coach-empty-title">${esc(t("No AI coach set up yet"))}</h2>
        <p>${esc(t("Your AI coach gives advice every morning and evening and reviews your week. Set it up once and its advice shows here."))}</p>
        <p class="actions"><a class="btn primary" href="#/coach/settings">${esc(t("Set up your AI coach"))}</a></p>
      </section>`;
    return;
  }
  if (stale()) return;
  view.innerHTML = `${coachHeadHtml("")}
    ${share ? "" : `<section class="card coach-section" data-coach-advice aria-labelledby="coach-advice-title" hidden><h2 id="coach-advice-title">${t("Today's advice: earlier versions")}</h2><p class="sub"><a href="#/dashboard">${t("Today's advice is on Today.")}</a></p><div data-coach-advice-body></div></section>`}
    <section class="card coach-section" aria-labelledby="coach-feed-title"><h2 id="coach-feed-title">${t("Messages from your AI coach")}</h2>
      <div data-coach-feed></div></section>
    <section class="card coach-section" aria-labelledby="coach-goals"><h2 id="coach-goals">${t("What your AI coach knows about you")}</h2><div data-profile></div></section>
    <section class="card coach-section" aria-labelledby="coach-rhythm"><h2 id="coach-rhythm">${t("Week and training block")}</h2><div data-rhythm></div></section>`;

  // Today's advice itself is on Today (#463); here only what Today does not hold: its earlier
  // versions and the continuity check (#115, shown only when the thread and what was sent
  // differ). The card stays out of sight when there is neither.
  const adviceCard = view.querySelector("[data-coach-advice]");
  if (adviceCard) {
    get("advice", {}, { timeoutMs: COACH_TIMEOUT_MS })
      .then(({ data }) => {
        if (stale() || !adviceCard.isConnected) return;
        const body = adviceCard.querySelector("[data-coach-advice-body]");
        body.innerHTML = `${versionsHtml(data)}<div data-coach-continuity></div>`;
        adviceCard.hidden = !body.querySelector("[data-advice-versions]");
        get("coach/continuity", {}, { timeoutMs: COACH_TIMEOUT_MS })
          .then(({ data: found }) => {
            const slot = adviceCard.querySelector("[data-coach-continuity]");
            if (stale() || !slot?.isConnected) return;
            slot.innerHTML = continuityHtml(found.findings);
            if (slot.innerHTML) adviceCard.hidden = false;
          })
          .catch(() => {});
      })
      .catch(() => {});
  }

  let dailyCoachingPromise = null;
  const dailyCoachingWaiters = new Set();
  const dailyCoaching = () => {
    if (!dailyCoachingPromise) {
      dailyCoachingPromise = get("daily-coaching", {}, { timeoutMs: COACH_TIMEOUT_MS });
      const promise = dailyCoachingPromise;
      for (const waiter of dailyCoachingWaiters) waiter(promise);
    }
    return dailyCoachingPromise;
  };
  const resetDailyCoaching = () => {
    dailyCoachingPromise = null;
  };
  const subscribeDailyCoaching = (waiter) => {
    dailyCoachingWaiters.add(waiter);
    if (dailyCoachingPromise) waiter(dailyCoachingPromise);
    return () => dailyCoachingWaiters.delete(waiter);
  };

  get("coach", {}, { timeoutMs: COACH_TIMEOUT_MS })
    .then(({ data }) => {
      if (stale() || !view.isConnected) return;
      const feedEl = view.querySelector("[data-coach-feed]");
      if (feedEl) {
        loadSection(
          feedEl,
          stale,
          "feed",
          (el) =>
            coachFeed(el, stale, {
              narrativeOn: false,
              dailyCoaching,
              resetDailyCoaching,
              subscribeDailyCoaching,
            }),
          resetDailyCoaching,
        );
      }
      // Today's morning and evening advice show once, at the top of the feed; this
      // section keeps the week and block reviews.
      loadSection(
        view.querySelector("[data-rhythm]"),
        stale,
        "daily",
        (el) => daily(el, stale, { dailyCoaching, resetDailyCoaching }),
        resetDailyCoaching,
      );
    })
    .catch(() => {
      loadSection(
        view.querySelector("[data-coach-feed]"),
        stale,
        "feed",
        (el) =>
          coachFeed(el, stale, {
            narrativeOn: false,
            dailyCoaching,
            resetDailyCoaching,
            subscribeDailyCoaching,
          }),
        resetDailyCoaching,
      );
      loadSection(
        view.querySelector("[data-rhythm]"),
        stale,
        "daily",
        (el) => daily(el, stale, { dailyCoaching, resetDailyCoaching }),
        resetDailyCoaching,
      );
    });

  loadSection(view.querySelector("[data-profile]"), stale, "profile", (el) => profile(el, stale));
  const rhythmPlaceholder = view.querySelector("[data-rhythm]");
  if (rhythmPlaceholder) rhythmPlaceholder.innerHTML = sectionLoading();
}

// Today's morning decision and evening review: the advice first, at most one caveat, numbers
// already turned into meaning by the model. A manual request works even when automatic
// reviews are off; a failed/interrupted/paused one needs an explicit retry.
function rhythmHtml(data) {
  const previous = data.weekly_previous
    ? dailyKindHtml("weekly", data.weekly_previous, {
        heading: t("Last week's review"),
        headingId: "daily-weekly-previous",
        showRequestButtons: false,
        showRefresh: false,
      })
    : "";
  return `${previous}${dailyKindHtml("weekly", data.weekly, { showRequestButtons: false, showRefresh: false })}${dailyKindHtml("block", data.block, { showRequestButtons: false, showRefresh: false })}`;
}

// Week and block reviews. Without an active coaching profile, the way to set it up.
async function daily(rhythmEl, stale, { dailyCoaching } = {}) {
  const { data } = await (dailyCoaching ? dailyCoaching() : get("daily-coaching", {}, { timeoutMs: COACH_TIMEOUT_MS }));
  if (stale() || !rhythmEl?.isConnected) return;
  if (!data.profile_active) {
    rhythmEl.innerHTML = `<p>${t("Set up your coaching approach in Settings.")} <a href="#/coach/memory">${t("Set up AI coach")}</a></p>`;
    return;
  }
  const rhythmState = captureViewState(rhythmEl);
  rhythmEl.innerHTML = rhythmHtml(data);
  restoreViewState(rhythmEl, rhythmState);
}

const COACH_ENTRY_TYPES = {
  activity_assessment: N("Activity review"),
  morning: N("Morning advice"),
  evening: N("Evening review"),
  weekly: N("Week review"),
  block: N("Block review"),
  note: N("Note"),
  plan_change: N("Plan change"),
  kb_change: N("Knowledge base change"),
  threshold_change: N("Threshold change"),
  data_check: N("Data check"),
};
const COACH_AUTHORS = {
  ai_coach: N("AI coach"),
  user: N("You"),
  legacy: N("Coach (before identities)"),
  system: N("System"),
  "client:shared": N("Shared link"),
  "client:coach-runner": N("AI coach"),
  portal: N("You"),
};

const COACH_FRESHNESS = {
  current: N("Current"),
  stale: N("Out of date"),
  needs_revision: N("Needs refresh"),
};
const CONFIRM_THRESHOLD = N("Confirm threshold");
const COACH_ADVICE_LABEL = N("AI coach advice");

function coachSummary(entry) {
  // A text in the card notation (#501) is shown whole; plain text keeps its first line.
  const card = isStructured(entry.text || "");
  let advice = entry.advice_text || (card ? entry.text : (entry.text || "").split("\n")[0]) || "";
  // The calendar's own reasons are fixed English texts ("moved in the calendar").
  if (entry.entry_type === "plan_change") advice = t(advice);
  let caveat = entry.caveat || (card ? "" : (entry.text || "").split("\n")[1]) || "";
  // A knowledge-base change (#236): its title in the portal language, then the reason.
  if (entry.entry_type === "kb_change") {
    const kb = entry.meta?.kb || {};
    const title = kb.title || entry.change?.title || "";
    advice = entry.meta?.action === "kb.change_revert"
      ? t("Knowledge base restored: {title}", { title })
      : t("Knowledge base changed: {title}", { title });
    if (entry.meta?.action === "kb.change_revert") caveat = "";
  }
  return { advice, caveat };
}

const REVISION_FLAGS = {
  large_beyond_horizon: N("Large change beyond the horizon."),
  no_clear_cause: N("No clear cause."),
  interrupted: N("Interrupted: a newer change went first, so your AI coach did not finish fine-tuning it."),
};

/** A plan revision (#229): the weeks it changed, and what its entry must say. */
function revisionLine(plan) {
  const weeks = (plan.weeks || []).map((w) => w.week).filter((n) => n != null);
  const bits = [weeks.length
    ? t("Plan revised: weeks {weeks}", { weeks: weeks.join(", ") })
    : t("Plan revised")];
  for (const flag of plan.flags || []) {
    if (REVISION_FLAGS[flag.kind]) bits.push(t(REVISION_FLAGS[flag.kind]));
    if (flag.kind === "setting" && flag.setting === "taper_weeks") {
      bits.push(t("Your chosen taper of {chosen} weeks did not fit before {race}: {used} weeks instead.", { chosen: flag.chosen, race: flag.race || "", used: flag.used }));
    } else if (flag.text && ["setting", "mobility", "core", "recent", "kb_rule_missing", "preferences", "preference"].includes(flag.kind)) {
      bits.push(flag.text);  // in the plan's language, like the entry (#126)
    }
  }
  return bits.join(" ");
}

// What a change to VibeSynergy's own plan did (meta.plan, #141), for its Details.
function planChangeLine(plan) {
  if (!plan || !plan.action) return "";
  const name = plan.name || "";
  const date = shortDay(plan.date);
  const sport = plan.sport ? sportName(plan.sport) : "";
  if (plan.action === "session_move" || (plan.action === "session_change" && plan.from_date)) {
    return t("Session moved: {name}, {from} to {date}", { name, from: shortDay(plan.from_date), date });
  }
  if (plan.action === "session_add") return t("Session added: {name}, {date}", { name, date });
  if (plan.action === "session_change") return t("Session changed: {name}, {date}", { name, date });
  if (plan.action === "session_skip") return t("Session taken out of the plan: {name}, {date}", { name, date });
  if (plan.action === "session_put_back") return t("Session put back in the plan: {name}, {date}", { name, date });
  if (plan.action === "week_note") return t("Week {week}: note changed", { week: plan.week });
  if (plan.action === "week_set") return t("Week {week}: changed", { week: plan.week });
  // A plan revision (#229): one rewrite of the season, with undo and comments.
  if (plan.action === "revision") return revisionLine(plan);
  if (plan.action === "revision_revert") return t("Plan revision {n} undone", { n: plan.revision });
  // Races and events (#91).
  if (plan.action === "race_add") return t("Race added: {name}, {date}", { name, date });
  if (plan.action === "race_change") return t("Race changed: {name}, {date}", { name, date });
  if (plan.action === "race_delete") return t("Race deleted: {name}, {date}", { name, date });
  if (plan.action === "event_add") return t("Event added: {name}, {date}", { name, date });
  if (plan.action === "event_change") return t("Event changed: {name}, {date}", { name, date });
  if (plan.action === "event_delete") return t("Event deleted: {name}, {date}", { name, date });
  if (plan.action === "week_target") {
    return plan.removed
      ? t("Week {week}: {sport} target removed", { week: plan.week, sport })
      : t("Week {week}: {sport} target changed", { week: plan.week, sport });
  }
  return "";
}

function coachDetailsHtml(entry, names) {
  const meta = entry.meta || {};
  const bits = [];
  if (entry.entry_type === "plan_change") {
    const line = planChangeLine(meta.plan);
    if (line) bits.push(esc(line));
    if (meta.version) bits.push(esc(t("Plan version {n}", { n: meta.version })));
    // Applied because you agreed in the chat with an AI app (#319); undo under Waiting for you.
    if (meta.chat) {
      bits.push(esc(t("Agreed in the chat with {name}: “{words}”", { name: meta.chat.app || "", words: meta.chat.confirmation || "" })));
      bits.push(`<a href="#/inbox?change=${esc(String(meta.chat.change_id))}">${esc(t("Undo under Waiting for you"))}</a>`);
    }
  }
  const author = authorLabel(entry, names);
  if (author) bits.push(`${t("Written by")}: ${esc(author)}`);
  const freshKey = entry.freshness || "current";
  if (freshKey !== "current") bits.push(esc(t(COACH_FRESHNESS[freshKey] || freshKey)));
  if (meta.model_id) bits.push(`${t("Model")}: ${esc(meta.model_id)}`);
  for (const key of ["prompt_version", "context_version", "policy_version", "evidence_version"]) {
    if (meta[key]) bits.push(`${esc(key)}: ${esc(String(meta[key]))}`);
  }
  const refs = meta.evidence_refs;
  if (refs?.length) bits.push(`${t("Evidence")}: ${esc(refs.join(", "))}`);
  if (meta.details) bits.push(esc(meta.details));
  if (entry.advice_mode === "safety" && (meta.coach_text || entry.entry_text)) {
    bits.push(`${t(COACH_ADVICE_LABEL)}: ${esc((meta.coach_text || entry.entry_text).split("\n")[0])}`);
  }
  if (!bits.length) return "";
  return `<details name="coach-entry-details"><summary>${t("Details")} ${summarySpan(t("{n} facts", { n: bits.length }))}</summary><p class="sub">${bits.join("<br>")}</p></details>`;
}

function retractorLabel(author, names) {
  return authorLabel({ author, meta: {} }, names);
}

function authorLabel(entry, names) {
  const known = COACH_AUTHORS[entry.author];
  if (known) return t(known);
  if (names && names[entry.author]) return names[entry.author];
  const stored = entry.meta && entry.meta.author_name;
  if (stored) return stored;
  return entry.author || "";
}

function coachEntryHtml(entry, names, { head = true } = {}) {
  const { advice, caveat } = coachSummary(entry);
  // A daily advice is "Advice" with the day it is for and when and why this version came
  // (#147), the same words as its notice; any other message keeps its type and time.
  const view = entry.advice_view || null;
  const type = view ? t("Advice") : t(COACH_ENTRY_TYPES[entry.entry_type] || entry.entry_type);
  const when = entry.at ? dayDateTime(entry.at) : "";
  // Only "out of date" is worth a chip; the rest of the bookkeeping sits in Details.
  const stale = entry.freshness === "stale" ? ` <span class="chip warning">${esc(t(COACH_FRESHNESS.stale))}</span>` : "";
  // An advisory AI coach's entry (#118): in the same day thread, marked, with who wrote it.
  const second = entry.second_opinion
    ? ` <span class="chip info" data-second-opinion-chip>${esc(t("Second opinion"))}</span> <span class="sub">${esc(authorLabel(entry, names))}</span>`
    : "";
  const confirm =
    entry.entry_type === "threshold_change" && entry.meta?.status === "proposed"
      ? `<button class="btn" type="button" data-threshold-confirm="${esc(String(entry.id))}">${t(CONFIRM_THRESHOLD)}</button>`
      : "";
  const safety = entry.safety_line
    ? `<p class="safety-line">${esc(t(entry.safety_line))}</p>`
    : "";
  // A plan change names its session: it links to the activity or opens to its steps (#181).
  const changed = entry.plan_session
    ? `<ul class="coach-sessions"><li>${workoutRefHtml(entry.plan_session, { label: (html) => withSportIcon(entry.plan_session.sport, html) })}</li></ul>`
    : "";
  // A plan revision or a KB change applied without asking (#236): what changed, undo and
  // comments, the same for both. The undo's own entry gets no actions.
  const applied = entry.change && !String(entry.meta?.action || "").endsWith("_revert")
    ? changeEntryHtml(entry.change)
    : "";
  const coach = `${coachTextHtml(advice)}${caveat ? `<p class="sub">${esc(caveat)}</p>` : ""}${sessionsHtml(entry.advice_sessions || entry.meta?.sessions)}${changed}${applied}`;
  const body = entry.advice_mode === "safety_override"
    ? `${safety}<details class="coach-note"><summary>${t("Your AI coach's note")}</summary>${coach}</details>`
    : `${safety}${coach}`;
  const gone = entry.retracted
    ? `<p class="sub coach-retraction" data-retraction>${esc(t("Retracted by {name} on {when}: {reason}", { name: retractorLabel(entry.retracted.by, names), when: userDateTime(entry.retracted.at), reason: entry.retracted.reason || "" }))}
        <button class="btn" type="button" data-retract-undo="${esc(String(entry.id))}">${esc(t("Undo retraction"))}</button></p>`
    : "";
  const menu = !entry.retracted && entry.id
    ? `<details class="coach-entry-menu" name="coach-retract"><summary>${esc(t("Retract this message"))}</summary>
        <label for="retract-reason-${esc(String(entry.id))}">${esc(t("Why should it go?"))}</label>
        <input class="btn" id="retract-reason-${esc(String(entry.id))}" type="text" maxlength="500" data-retract-reason>
        <button class="btn" type="button" data-retract="${esc(String(entry.id))}">${esc(t("Retract"))}</button>
        <p class="sub">${esc(t("The message stays in the history, struck through. You can undo this."))}</p></details>`
    : "";
  return `<article class="coach-entry${entry.retracted ? " coach-retracted" : ""}" data-entry-type="${esc(entry.entry_type || "")}">
    <header><span class="chip ${entryTone(entry.entry_type)}">${esc(type)}</span>${second} ${view ? (head ? viewHeadHtml(view) : "") : `<span class="sub">${esc(when)}</span>`}${stale}</header>
    ${gone}
    <div${entry.retracted ? ' class="coach-struck"' : ""}>${body}</div>
    ${entry.retracted ? "" : confirm}
    ${coachDetailsHtml(entry, names)}
    ${entry.retracted ? "" : repliesHtml(entry)}
    ${menu}
  </article>`;
}

async function coachFeed(
  el,
  stale,
  { narrativeOn = true, dailyCoaching, resetDailyCoaching, subscribeDailyCoaching } = {},
) {
  const reload = () => {
    resetDailyCoaching?.();
    return coachFeed(el, stale, {
      narrativeOn,
      dailyCoaching,
      resetDailyCoaching,
      subscribeDailyCoaching,
    });
  };
  const showRetracted = el._showRetracted === true;
  const [feedReply, clientReply] = await Promise.all([
    get("coach/feed", showRetracted ? { include_retracted: "true" } : {}, { timeoutMs: COACH_TIMEOUT_MS }),
    get("mcp_clients").catch(() => ({ data: { names: {} } })),
  ]);
  const data = feedReply.data;
  const names = clientReply.data?.names || {};
    if (stale() || !el.isConnected) return;
    const entries = data.entries || [];
    // What is current first; older messages in a collapsed archive with a type filter.
    const { current, archive } = splitCurrent(entries, isoToday());
    const byDay = (list) => {
      const groups = new Map();
      for (const entry of list) {
        // An advice under the day it is for (#138): the evening advice under tomorrow.
        const day = entry.advice_day || entry.for_date || (entry.at ? entry.at.slice(0, 10) : "");
        if (!groups.has(day)) groups.set(day, []);
        groups.get(day).push(entry);
      }
      return [...groups.keys()].sort((a, b) => b.localeCompare(a)).map((day) => `<section class="coach-day"><h3 class="sub">${esc(longDate(day))}</h3>
          ${groups.get(day).map((entry) => coachEntryHtml(entry, names)).join("")}</section>`).join("");
    };
    const types = [...new Set(archive.map((e) => e.entry_type))].filter(Boolean);
    const filter = types.length > 1
      ? `<label class="sub">${esc(t("Show"))} <select class="btn" data-archive-type><option value="">${esc(t("All messages"))}</option>${types.map((type) => `<option value="${esc(type)}">${esc(t(COACH_ENTRY_TYPES[type] || type))}</option>`).join("")}</select></label>`
      : "";
    const feed = entries.length
      ? `${current.length ? byDay(current) : `<p class="sub">${esc(t("Nothing new from your AI coach today or yesterday."))}</p>`}
        ${archive.length ? `<details class="collapsible coach-archive"><summary>${esc(t("Earlier messages ({n})", { n: archive.length }))}</summary>${filter}<div data-archive-list>${byDay(archive)}</div></details>` : ""}`
      : `<p class="empty">${t("No advice from your AI coach yet for this period.")}</p>`;
    el.innerHTML = `<div class="coach-today" data-coach-today hidden></div><p class="sub" data-coach-status role="status" aria-live="polite"></p>
      <label class="sub"><input type="checkbox" data-show-retracted${showRetracted ? " checked" : ""}> ${esc(t("Show retracted messages"))}</label>
      <div class="coach-feed">${feed}</div>`;
    el.querySelector("[data-show-retracted]")?.addEventListener("change", (event) => {
      el._showRetracted = event.target.checked;
      reload();
    });
    for (const button of el.querySelectorAll("[data-retract]")) {
      button.addEventListener("click", async () => {
        const input = button.parentElement.querySelector("[data-retract-reason]");
        const status = el.querySelector("[data-coach-status]");
        if (!input.value.trim()) {
          status.textContent = t("Write a reason first.");
          input.focus();
          return;
        }
        button.disabled = true;
        try {
          await post(`coach/retract/${button.dataset.retract}`, { reason: input.value });
          await reload();
        } catch (error) {
          if (!stale() && el.isConnected) status.textContent = t(error.message);
          button.disabled = false;
        }
      });
    }
    for (const button of el.querySelectorAll("[data-retract-undo]")) {
      button.addEventListener("click", async () => {
        button.disabled = true;
        try {
          await post(`coach/retract/${button.dataset.retractUndo}/undo`);
          await reload();
        } catch (error) {
          const status = el.querySelector("[data-coach-status]");
          if (!stale() && el.isConnected) status.textContent = t(error.message);
          button.disabled = false;
        }
      });
    }
    el.querySelector("[data-archive-type]")?.addEventListener("change", (event) => {
      const wanted = event.target.value;
      for (const article of el.querySelectorAll("[data-archive-list] .coach-entry")) {
        article.hidden = Boolean(wanted) && article.dataset.entryType !== wanted;
      }
      for (const day of el.querySelectorAll("[data-archive-list] .coach-day")) {
        day.hidden = ![...day.querySelectorAll(".coach-entry")].some((a) => !a.hidden);
      }
    });
    if (!narrativeOn) {
      const todaySlot = el.querySelector("[data-coach-today]");
      let watch = 0;
      const paintToday = (promise) => {
        const generation = ++watch;
        promise
          .then((dailyRes) => {
            if (generation !== watch || stale() || !el.isConnected || !todaySlot?.isConnected) return;
            todaySlot.hidden = false;
            todaySlot.innerHTML = ["morning", "evening"]
              .map((kind) =>
                dailyKindHtml(kind, dailyRes.data[kind], {
                  // Today's advice appears only here; the ids stay distinct from
                  // the day page's own daily-* headings.
                  headingId: `coach-today-${kind}`,
                  showRequestButtons: false,
                  showRefresh: false,
                }),
              )
              .join("");
          })
          .catch(() => {
            // A later successful retry can still fill this slot. Do not fail the feed.
            if (generation !== watch || !todaySlot?.isConnected) return;
            todaySlot.hidden = true;
          });
      };
      el._stopDailyWatch?.();
      if (subscribeDailyCoaching) {
        el._stopDailyWatch = subscribeDailyCoaching(paintToday);
        dailyCoaching?.();
      } else {
        paintToday(
          dailyCoaching
            ? dailyCoaching()
            : get("daily-coaching", {}, { timeoutMs: COACH_TIMEOUT_MS }),
        );
      }
    }
    bindReplies(el, (id) => entries.find((entry) => entry.id === id));
    bindChangeEntries(el, reload);
    const status = el.querySelector("[data-coach-status]");
    for (const button of el.querySelectorAll("[data-threshold-confirm]")) {
      button.addEventListener("click", async () => {
        button.disabled = true;
        status.textContent = "";
        try {
          await post(`coach/threshold-confirm/${button.dataset.thresholdConfirm}`);
          if (!stale() && el.isConnected) status.textContent = t("Saved.");
          await reload();
        } catch (error) {
          if (!stale() && el.isConnected) status.textContent = error.message;
          button.disabled = false;
        }
      });
    }
}
