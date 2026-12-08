// The start page, Vandaag (#/dashboard, #/dashboard/<date>; #247 phase 2): tiles for the
// advice and the plan, the check-in, recovery, form, the week, what is coming up, the day in
// numbers and complaints, which you can reorder and hide. Each tile is one row of an
// accordion (dash_tile.js, #168): closed, its title and one line of key figures; one open at
// a time, today's advice when the page opens.
// #/today and #/day/<date> land here (#/calendar opens Plan → Calendar, #/diary Today → Diary).
import { summarySpan, workoutLine } from "../accordion.js";
import { captureViewState, restoreViewState } from "../refresh_state.js";
import { get, post, prefs as loadAllPrefs } from "../api.js";
import { recoverySummaryText } from "../recovery_summary.js";
import { dashboardCoachingHtml, dashboardCoachingPlan, dayCoachingHtml } from "../daily_review.js";
import { adviceHtml, adviceLevel, bindAdviceRefresh, tomorrowAdviceHtml } from "../daily_advice.js";
import { addDays, esc, hoursMinutes, isNum, km, longDate, number, sourceName, sportName, weekday } from "../format.js";
import { bindEffort, effortHtml } from "../effort.js";
import { N, t } from "../i18n.js";
import { weekRecords } from "../bests_block.js";
import { formTileEmpty, formTileHtml, formTileLine, mountFormTileChart } from "../form_block.js";
import { deviationText, planLinesHtml, statusWord } from "../plan_lines.js";
import { checkinComplete, checkinLine, mountQuickLog } from "../quicklog.js";
import { sportIcon, sportKey, withSportIcon } from "../symbols.js";
import { weekProgressHtml, weekSummary } from "../week_progress.js";
import { dayJournalHtml, dayLineText, emptyDayBlocks, measurementsHtml, mountDayDetails } from "./day.js";
import { mountArrange, mountUpcoming } from "../start_blocks.js";
import { bindTiles, currentTile, openTileId, setTileLine, tileHtml } from "../dash_tile.js";
import { arrangedBlocks } from "../start_layout.js";
import { bindSetupGuide, setupGuideHtml } from "../setup_guide.js";
import { groupWaitingHtml } from "../group_training.js";
import { bindAskSteps, bindWatchRetry, watchCheckHtml } from "../garmin_watch.js";
import { weatherHtml } from "../weather_day.js";
import { workoutHtml } from "../workout_text.js";

const PHASES = { build: N("Build"), peak: N("Peak"), taper: N("Taper"), race_week: N("Race week"), recovery: N("Recovery") };
const CHIP = {
  done: ["good", N("done")],
  changed: ["warning", N("≈ changed")],
  missed: ["warning", N("missed")],
  uncertain: ["info", N("match uncertain")],
  today: ["planned", N("today")],
  upcoming: ["planned", N("upcoming")],
  rest: ["", N("Rest")],
};
const CHIP_MARK = { done: "✓", missed: "✗" };
const TRAINING = new Set(["workout", "plan_workout"]);
const RECOVERY_ROWS = [
  ["hrv.night_avg", N("HRV"), "ms"],
  ["sleep.duration", N("Sleep"), "s"],
  ["hr.resting", N("Resting heart rate"), "bpm"],
];

const COACHING_TIMEOUT_MS = 15000;

function errorHtml() {
  return `<p class="notice error">${esc(t("This part could not load"))} · <button type="button" class="btn" data-block-retry>${t("Retry")}</button></p>`;
}

function failed(block) {
  return Boolean(block && block.error);
}

async function fetchDailyCoaching(date) {
  try {
    const row = await get("daily-coaching", { date }, { timeoutMs: COACHING_TIMEOUT_MS });
    return { ok: true, data: row.data };
  } catch {
    return { ok: false };
  }
}

const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/;

// Training weeks run Monday to Sunday (the plan's weeks).
function weekStartMonday(day) {
  return addDays(day, -((new Date(`${day}T00:00:00Z`).getUTCDay() + 6) % 7));
}

function dayHref(date, today) {
  return date === today ? "#/dashboard" : `#/dashboard/${date}`;
}

export async function render(view, { args, query, meta, stale }) {
  const today = meta.data.today;
  // Any day opens: a past one with what happened, a coming one with what is planned (#8).
  const date = args?.[0] && ISO_DAY.test(args[0]) ? args[0] : today;
  const isToday = date === today;
  const isFuture = date > today;
  const share = meta.data.share ? new Set(meta.data.share.pages) : null;
  const can = (...pages) => !share || pages.some((page) => share.has(page));
  const showBoard = isToday && can("dashboard");
  const showDay = can("today", "day");
  const showMeasured = showDay && !isFuture; // nothing measured yet on a coming day
  const timelinePromise = showMeasured ? get("day", { date }) : null; // slower: drawn when it arrives
  timelinePromise?.catch(() => {}); // reported where it is drawn
  const [boardReply, dayReply, prefs, setup] = await Promise.all([
    showBoard ? get("dashboard") : null,
    showDay ? get("today", { date }) : null,
    // Tile order, hidden and folded tiles; a shared view has no prefs and gets the defaults.
    share ? {} : loadAllPrefs().then((reply) => reply.data || {}, () => ({})),
    // The "Get started" guide: only for the owner, on today's page.
    !share && isToday ? get("setup").then((reply) => reply.data, () => null) : null,
  ]);
  if (stale()) return;
  document.title = `${isToday ? t("Today") : longDate(date)} · VibeSynergy`;
  const d = boardReply?.data || { date };
  const zone = (boardReply || dayReply)?.meta?.timezone;
  const viewState = captureViewState(view);
  // The tile that was open on this page before a redraw stays open (undefined: first draw).
  const previousTile = currentTile(view);

  // On a phone the guide waits behind its heading, so today's advice stays on the first
  // screen; when the guide is all there is (nothing connected yet), it is open.
  const narrow = window.matchMedia?.("(max-width: 600px)").matches;
  const guide = setupGuideHtml(setup, { open: !narrow || Boolean(d.onboarding) });
  if (d.onboarding) {
    // Nothing connected and nothing measured yet: the guide is the page. Put away, the one
    // step that makes the page work stays.
    view.innerHTML = `
      <div class="page-head"><h1>${t("Today")}</h1></div>
      ${guide || `<section class="card" aria-labelledby="dash-connect-title">
        <h2 id="dash-connect-title">${t("Connect Garmin")}</h2>
        <p>${t("Connect Garmin to see what to do today.")}</p>
        <p><a class="btn primary" href="#/settings/data/sources">${t("Connect Garmin")}</a></p>
      </section>`}`;
    bindSetupGuide(view, () => !stale() && render(view, { args, query, meta, stale }));
    return;
  }

  const canDiary = isToday && (!share || (share.has("diary") && meta.data.share.can_write));
  const complaints = showBoard ? complaintsHtml(d.injuries) : "";
  const day = dayReply?.data.day;
  const journal = day ? dayJournalHtml(day.journal, { checkin: !isToday, injuries: !isToday, linkActivities: can("activities") }) : "";
  const measured = showMeasured && day ? measurementsHtml(day.body_measurements || [], meta.data.metrics, dayReply.meta.timezone) : "";
  // Filled in for today, the check-in moves to the bottom (02-12-2026).
  const checkedIn = canDiary && checkinComplete(day?.journal?.checkin);
  // The tiles (#247): each piece of information has one place. The next race is only in the
  // header, today's plan only in the advice, sleep in Recovery, form in Form, weight and the
  // body on Health, best efforts on Training (a new one shows in This week).
  const html = {};
  if (showBoard) {
    html.advice = tileHtml({
      id: "advice",
      title: t("Advice for today"),
      titleId: "dash-today-title",
      kicker: true,
      className: `dash-today verdict ${esc(adviceLevel(d.advice))}`,
      line: adviceLine(d.advice, failed(d.plan) ? null : d.plan?.today),
      body: `<div data-dash-advice>${todayAdviceHtml(d, !share)}</div>
          ${tomorrowAdviceHtml(d.advice_tomorrow, d.date)}
          ${share ? "" : sleepCheckHtml(d.verdict)}
          <div class="dash-plan">
            ${planHtml(failed(d.plan) ? null : d.plan?.today, share)}
            ${completedHtml(d.completed?.activities, d.completed, share, { editable: true })}
          </div>
          ${share || failed(d.group_trainings) ? "" : groupWaitingHtml(d.group_trainings)}
          ${share ? "" : `<div data-dash-watch></div>`}
          ${!can("coach") || d.advice?.mode === "rules" || d.advice?.mode === "off" ? "" : `<div class="dash-coach" data-dash-coaching><p class="sub" role="status">${esc(t("Loading…"))}</p></div>`}`,
    });
  } else if (dayReply) {
    const planned = dayReply.data.plan.filter((row) => TRAINING.has(row.kind));
    html.advice = `<div class="dash-block-group">
        ${tileHtml({
          id: "advice",
          title: isFuture ? t("Planned") : t("Plan and done"),
          titleId: "dash-plan-title",
          className: "dash-today",
          line: dayPlanLine(planned, isFuture ? [] : day.activities),
          body: `<div class="dash-plan dash-plan-first">
            ${planHtml(planned, share)}
            ${isFuture ? "" : completedHtml(day.activities, null, share)}
          </div>
          ${isFuture && !share ? `<div data-day-weather></div>` : ""}`,
        })}
        ${!can("coach") ? "" : `<section class="card" aria-labelledby="day-coaching"><div data-day-coaching><h2 id="day-coaching">${t("Coaching")}</h2><p class="sub" role="status">${t("Loading…")}</p></div></section>`}
      </div>`;
  }
  // Still to fill in, the check-in is an open card that asks (open work on top); filled in,
  // it is a tile like the others, at the bottom, its line the answers.
  if (canDiary) {
    html.checkin = checkedIn
      ? tileHtml({ id: "checkin", title: t("Check-in"), titleId: "dash-checkin-title", className: "dash-checkin", line: checkinLine(day?.journal?.checkin), body: `<div data-dash-checkin></div>` })
      : `<section class="card dash-checkin" aria-labelledby="dash-checkin-title"><h2 id="dash-checkin-title">${t("Check-in")}</h2><div data-dash-checkin></div></section>`;
  }
  if (showBoard) {
    const night = showMeasured && day?.sleep ? `<h3>${t("Last night")}</h3><div data-day-sleep></div>` : "";
    html.recovery = tileHtml({
      id: "recovery",
      title: t("Recovery"),
      titleId: "dash-recovery-title",
      className: "dash-recovery",
      line: recoveryLine(d.recovery, d.advice),
      body: `${recoveryHtml(d.recovery, d.advice)}${night}
      ${can("recovery") ? `<p class="sub"><a href="#/recovery">${t("Health → Recovery")}</a></p>` : ""}`,
    });
    // Without any load yet the tile is left out and named in the "not shown" line.
    html.form = failed(d.load) || formTileEmpty(d.load)
      ? ""
      : tileHtml({ id: "form", title: t("Form"), titleId: "dash-form-title", className: "dash-form", lineHtml: formTileLine(d.load), body: formTileHtml(d.load, { linkForm: can("zones", "training") }) });
    html.week = tileHtml({ id: "week", title: t("This week"), titleId: "dash-week-title", className: "dash-week", line: weekLine(d.week, d.week_progress), body: weekHtml(d.week, today, d.week_progress, share) });
    // What is coming: closed, the next day with something planned; open, the week. The
    // calendar is Plan → Calendar.
    html.upcoming = tileHtml({
      id: "upcoming",
      title: t("Coming up"),
      titleId: "calendar-title",
      className: "dash-upcoming-card",
      line: t("Loading…"),
      body: `<div data-upcoming><p class="sub" role="status">${t("Loading…")}</p></div>
        ${can("schedule") ? `<p class="sub"><a href="#/schedule">${t("Plan → Calendar")}</a></p>` : ""}`,
    });
  }
  if (dayReply) html.day = dayTileHtml({ isToday, showMeasured, journal, measured, line: showMeasured ? dayLineText(dayReply, meta.data.metrics, day.journal?.notes?.length || 0) : "" });
  if (complaints) html.complaints = tileHtml({ id: "complaints", title: t("Complaints"), titleId: "dash-complaints-title", className: "dash-complaints", line: complaintsLine(d.injuries), body: complaints });
  // Tiles with nothing to show are left out and named in one line below. What Recovery
  // already shows is not repeated as a key number; weight lives on Health → Body.
  const hiddenIds = new Set(Array.isArray(prefs.dashboard_hidden) ? prefs.dashboard_hidden : []);
  const shownMetrics = [
    ...(html.recovery && !hiddenIds.has("recovery") ? RECOVERY_ROWS.map(([metric]) => metric) : []),
    "body.weight",
  ];
  const empty = [];
  if (showBoard && (failed(d.load) || formTileEmpty(d.load))) empty.push("form");
  if (showMeasured && dayReply) {
    const gone = emptyDayBlocks(dayReply, meta.data.metrics, shownMetrics);
    const noSleepHere = isToday || gone.includes("sleep");
    if (gone.includes("numbers") && gone.includes("other") && noSleepHere && !journal && !measured) empty.push("day");
  }
  const blocks = arrangedBlocks(prefs, Object.keys(html), empty, { checkedIn });
  const shownIds = new Set(blocks.filter((block) => !block.hidden && !block.noData).map((block) => block.id));
  const canArrange = !share;
  const openTile = openTileId({ section: query?.get?.("section"), previous: previousTile, shown: [...shownIds] });
  view.innerHTML = `
    ${headerHtml(d, zone, { date, today, showBoard })}
    ${narrow ? "" : guide}
    <div class="dash-blocks" data-dash-blocks>${layoutHtml(blocks, html)}</div>
    <p class="sub dash-nodata" data-dash-nodata hidden></p>
    ${canArrange ? `<div class="dash-arrange-foot">
      <button class="btn" type="button" data-arrange-toggle aria-controls="dash-arrange" aria-expanded="${arrangeOpen}">${t("Arrange the start page")}</button>
      <section class="card dash-arrange" id="dash-arrange" aria-labelledby="dash-arrange-title"${arrangeOpen ? "" : " hidden"}></section>
    </div>` : ""}`;

  bindAdviceRefresh(view, { stale, done: () => (stale() ? null : render(view, { args, query, meta, stale })) });
  bindSleepCheck(view, date, { args, query, meta, stale });
  bindDayPicker(view, today);
  for (const button of view.querySelectorAll("[data-block-retry]")) {
    button.addEventListener("click", () => {
      if (!stale()) render(view, { args, query, meta, stale });
    });
  }
  // One tile open: the one asked for, the one open before a redraw, else today's advice.
  const opened = openTile && view.querySelector(`details[data-tile="${openTile}"]`);
  if (opened) opened.open = true;
  // The form chart is drawn when its tile is open: it loads six weeks and needs its size.
  const onOpen = (id) => {
    if (id === "form") mountFormTileChart(view.querySelector("[data-form-chart-host]"), stale);
  };
  bindTiles(view.querySelector("[data-dash-blocks]"), { onOpen });
  const noData = { share, sourceConnected: setup ? setup.steps.source : true };
  paintNoData(view, blocks, noData);
  if (narrow && guide) {
    // On a phone the advice and the check-in keep the first screen; the guide follows them.
    const anchor = view.querySelector('[data-block="checkin"]') || view.querySelector('[data-block="advice"]');
    if (anchor) anchor.insertAdjacentHTML("afterend", guide);
    else view.querySelector("[data-dash-blocks]")?.insertAdjacentHTML("beforebegin", guide);
  }
  bindSetupGuide(view);
  if (canArrange) bindArrange(view, { blocks, prefs, empty, checkedIn, noData, ctx: { args, query, meta, stale } });
  const checkin = view.querySelector("[data-dash-checkin]");
  if (checkin) mountQuickLog(checkin, meta, stale, { variant: "dashboard" });
  bindComplaints(view, { args, query, meta, stale });
  bindDoneEffort(view);
  if (shownIds.has("advice") && showBoard && can("coach")) {
    const coachingHost = view.querySelector("[data-dash-coaching]");
    Promise.all([
      fetchDailyCoaching(d.date),
      fetchDailyCoaching(addDays(d.date, -1)),
    ]).then(([todayReply, yesterdayReply]) => {
      fillCoaching(coachingHost, d, todayReply, yesterdayReply, stale);
    });
  }
  if (shownIds.has("advice") && !isToday && can("coach")) {
    fetchDailyCoaching(date).then((reply) => {
      const host = view.querySelector("[data-day-coaching]");
      if (stale() || !host?.isConnected) return;
      host.innerHTML = reply.ok
        ? dayCoachingHtml(reply.data)
        : `<h2 id="day-coaching">${t("Coaching")}</h2><p role="alert">${t("Morning and evening coaching is unavailable.")}</p>`;
    });
  }
  const work = [];
  // "Are your workouts on your watch?" (#232): on Today since #424 phase b, for the coming
  // days of the plan; nothing without a plan.
  const watchHost = view.querySelector("[data-dash-watch]");
  if (watchHost) {
    work.push(
      get("planning", { week: weekStartMonday(today) }).then((reply) => {
        if (stale() || !watchHost.isConnected) return;
        watchHost.innerHTML = watchCheckHtml(reply.data?.horizon, false);
        bindWatchRetry(watchHost);
        bindAskSteps(watchHost);
      }, () => {}),
    );
  }
  const weatherHost = view.querySelector("[data-day-weather]");
  if (weatherHost) {
    // The forecast reaches 14 days; a later day simply shows none. Not in a shared view:
    // the forecast says where (your weather place, or where you last trained outside).
    work.push(
      get("weather").then((reply) => {
        if (stale() || !weatherHost.isConnected) return;
        const forecast = (reply.data?.days || []).find((w) => w.date === date);
        weatherHost.innerHTML = weatherHtml(forecast, reply.data?.location);
      }, () => {}),
    );
  }
  const hosts = {
    numbers: view.querySelector("[data-day-numbers]"),
    sleep: view.querySelector("[data-day-sleep]"),
    timeline: view.querySelector("[data-timeline]"),
    other: view.querySelector("[data-day-other]"),
  };
  if (dayReply && Object.values(hosts).some(Boolean)) {
    work.push(
      mountDayDetails(hosts, { date, today, meta, stale, reply: dayReply, timelinePromise, shown: shownMetrics }).then((result) => {
        if (stale()) return;
        const names = [...view.querySelectorAll("[data-day-other] .domains > .card > h3")].map((h) => h.textContent.trim());
        const other = view.querySelector("[data-day-other-wrap]");
        if (other) other.hidden = !names.length;
        const summary = view.querySelector("[data-other-summary]");
        if (summary && names.length) summary.textContent = t("Other measurements: {names}", { names: names.join(", ") });
        // The timeline is known now: drawn when it has something, else left out of the tile.
        const wrap = view.querySelector("[data-timeline-wrap]");
        if (wrap && result?.timelineEmpty != null) {
          wrap.hidden = result.timelineEmpty;
          result.draw?.();
        }
      }),
    );
  }
  const upcoming = view.querySelector("[data-upcoming]");
  if (upcoming) {
    mountUpcoming(upcoming, { today, stale, linkActivities: can("activities"), skipToday: shownIds.has("advice") && showBoard })
      .then((line) => {
        if (!stale()) setTileLine(view, "upcoming", { text: line });
      });
  }
  const records = view.querySelector("[data-week-records]");
  if (records) work.push(mountWeekRecords(records, { today, stale, linkActivities: can("activities") }));
  await Promise.all(work);
  if (stale()) return;
  if (pendingFocus) {
    view.querySelector(pendingFocus)?.focus();
    pendingFocus = null;
  } else {
    restoreViewState(view, viewState);
  }
}

// The day tile (#247): folded, one line (steps, stress, Body Battery, notes); open, the key
// numbers with their last 14 days, the timeline, the other measurements, what you noted and
// what was measured (weight, blood pressure). On another day it also holds that night.
function dayTileHtml({ isToday, showMeasured, journal, measured, line }) {
  const title = isToday ? t("The day in numbers") : t("This day in numbers");
  const noted = journal || (!isToday ? `<p class="sub">${t("Nothing noted for this day.")}</p>` : "");
  const closed = showMeasured ? line || t("Nothing recorded for this day yet.") : journal ? "" : t("Nothing noted for this day.");
  return tileHtml({ id: "day", title, titleId: "dash-day-title", className: "dash-day", line: closed, body: `
    ${showMeasured ? `<div data-day-numbers></div>` : ""}
    ${showMeasured && !isToday ? `<h3>${t("Sleep")}</h3><div data-day-sleep></div>` : ""}
    ${showMeasured ? `<div data-timeline-wrap><h3>${t("Timeline")}</h3><div data-timeline></div></div>` : ""}
    ${showMeasured ? `<details class="collapsible" data-day-other-wrap><summary data-other-summary>${t("Other measurements")}</summary><div data-day-other></div></details>` : ""}
    ${noted ? `<div class="day-diary"><h3>${isToday ? t("Noted today") : t("This day in your diary")}</h3>${noted}</div>` : ""}
    ${measured ? `<h3>${isToday ? t("Measured today") : t("Measured on this day")}</h3>${measured}` : ""}` });
}

// A new best of the last 12 months set this week, in the week tile (#247).
async function mountWeekRecords(host, { today, stale, linkActivities }) {
  const monday = addDays(today, -((new Date(`${today}T12:00:00Z`).getUTCDay() + 6) % 7));
  try {
    const { data } = await get("bests", { sport: "all", period: "last_365d" });
    if (stale() || !host.isConnected) return;
    const found = weekRecords(data, monday);
    if (!found.length) return;
    const item = ({ label, value, ref }) => {
      const name = esc(ref.name || sportName(ref.sport));
      const link = linkActivities && ref.activity ? `<a href="#/activity/${encodeURIComponent(ref.activity)}">${name}</a>` : name;
      return `<li>${esc(label)}: <b>${esc(value)}</b> · ${link}</li>`;
    };
    host.innerHTML = `<h3>${esc(found.length === 1 ? t("New record this week") : t("New records this week"))}</h3>
      <p class="sub">${esc(t("Your best of the last 12 months."))}</p><ul class="trends">${found.map(item).join("")}</ul>`;
    host.hidden = false;
  } catch {
    // no record line; the week itself is shown
  }
}

// Whether the arrange panel is open, and what to focus after a redraw it caused; kept across
// the page's own reloads (refresh, a block shown again).
let arrangeOpen = false;
let pendingFocus = null;

// Blocks in order: wide ones span the page; the others flow two columns wide on a large
// screen (top to bottom, then the next column), so the reading order is the chosen order.
function layoutHtml(blocks, html) {
  let out = "";
  let flow = "";
  const close = () => {
    if (flow) out += `<div class="dash-flow">${flow}</div>`;
    flow = "";
  };
  for (const block of blocks) {
    // Left out for lack of data: not drawn, named in the line below the tiles.
    if (block.hidden || block.noData || !html[block.id]) continue;
    const piece = `<div class="dash-block" data-block="${esc(block.id)}">${html[block.id]}</div>`;
    if (block.wide) {
      close();
      out += piece;
    } else {
      flow += piece;
    }
  }
  close();
  return out || `<p class="empty">${t("Every block is hidden. Choose Arrange the start page to show them again.")}</p>`;
}

// One line for the blocks that are left out because they have nothing to show yet.
function paintNoData(view, blocks, { share, sourceConnected }) {
  const line = view.querySelector("[data-dash-nodata]");
  if (!line) return;
  const names = blocks.filter((block) => block.noData && !block.hidden).map((block) => t(block.short || block.label));
  line.hidden = !names.length;
  if (!names.length) return;
  const link = share ? "" : ` <a href="#/settings/data/sources">${esc(sourceConnected ? t("Check your sources") : t("Connect a source"))}</a>`;
  line.innerHTML = `${esc(t("Not shown, no data yet: {names}.", { names: names.join(", ") }))}${link}`;
}

// Put the blocks already on the page in a new order, without loading anything again.
function relayout(container, blocks) {
  const byId = Object.fromEntries([...container.querySelectorAll("[data-block]")].map((el) => [el.dataset.block, el]));
  const fragment = document.createDocumentFragment();
  let flow = null;
  for (const block of blocks) {
    const el = byId[block.id];
    if (block.hidden || !el) continue;
    el.hidden = Boolean(block.noData); // left out for lack of data
    if (block.wide) {
      flow = null;
      fragment.append(el);
    } else {
      if (!flow) {
        flow = document.createElement("div");
        flow.className = "dash-flow";
        fragment.append(flow);
      }
      flow.append(el);
    }
  }
  container.replaceChildren(fragment);
  if (!container.children.length) container.innerHTML = `<p class="empty">${t("Every block is hidden. Choose Arrange the start page to show them again.")}</p>`;
}

function bindArrange(view, { blocks, prefs, empty, checkedIn, noData, ctx }) {
  const panel = view.querySelector("#dash-arrange");
  const toggle = view.querySelector("[data-arrange-toggle]");
  const container = view.querySelector("[data-dash-blocks]");
  if (!panel || !toggle) return;
  const available = blocks.map((block) => block.id);
  mountArrange(panel, {
    blocks,
    prefs,
    onChange: (next, change) => {
      const arranged = arrangedBlocks(next, available, empty, { checkedIn });
      const missing = arranged.some((block) => !block.hidden && !block.noData && !container.querySelector(`[data-block="${block.id}"]`));
      // A tile shown again, or an empty one pinned, has to load: draw the page again, with
      // focus back where it was.
      if (missing || "dashboard_pinned" in (change?.changes || {})) {
        const active = document.activeElement;
        pendingFocus = active?.dataset?.show ? `#dash-arrange input[data-show="${active.dataset.show}"]` : "#dash-arrange [data-arrange-reset]";
        if (!ctx.stale()) render(view, ctx);
        return;
      }
      relayout(container, arranged);
      paintNoData(view, arranged, noData);
    },
  });
  toggle.addEventListener("click", () => {
    arrangeOpen = panel.hidden;
    panel.hidden = !arrangeOpen;
    toggle.setAttribute("aria-expanded", String(arrangeOpen));
    if (arrangeOpen) panel.querySelector("input, button")?.focus();
  });
  panel.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    arrangeOpen = false;
    panel.hidden = true;
    toggle.setAttribute("aria-expanded", "false");
    toggle.focus();
  });
}

function bindDayPicker(view, today) {
  view.querySelector("[data-day-picker]")?.addEventListener("change", (event) => {
    const value = event.target.value;
    if (value && ISO_DAY.test(value)) location.hash = dayHref(value, today);
  });
}

function headerHtml(d, zone, { date, today, showBoard }) {
  const isToday = date === today;
  const warning = showBoard ? syncWarning(d.delivery) : "";
  const tune = showBoard ? tuneUpHtml(d.supporting) : "";
  const race = showBoard ? raceLine(d) : "";
  const title = capitalise(longDate(date));
  const next = `<a class="btn" href="${dayHref(addDays(date, 1), today)}" aria-label="${esc(t("Next day"))}">›</a>`;
  return `<header class="dash-head">
    <div class="dash-head-text">
      <h1>${esc(title)}</h1>
      ${race ? `<p class="dash-race">${esc(race)}</p>` : ""}
      ${tune}
    </div>
    <div class="dash-head-status">
      <nav class="stepper" aria-label="${esc(t("Days"))}">
        <a class="btn" href="${dayHref(addDays(date, -1), today)}" aria-label="${esc(t("Previous day"))}">‹</a>
        <input class="btn" type="date" value="${esc(date)}" aria-label="${esc(t("Choose a date"))}" data-day-picker>
        ${next}
        ${isToday ? "" : `<a class="btn" href="#/dashboard">${t("Today")}</a>`}
      </nav>
    </div>
    ${warning}
  </header>`;
}

function capitalise(text) {
  return text ? text[0].toLocaleUpperCase() + text.slice(1) : text;
}

function raceLine(d) {
  const race = d.next_race;
  if (!race?.name) return "";
  // The phase as the plan has it (#229): the taper and race week by name, else the plan
  // week's own phase ("Base 2"), else Build.
  const phase = d.plan_phase?.phase;
  const tapering = phase === "taper" || phase === "race_week";
  const own = !tapering && d.plan_phase?.week_phase;
  const phaseLabel = own ? own : phase ? t(PHASES[phase] || phase) : "";
  const n = Number(race.days_to_go);
  const raceBit = n === 0
    ? t("{name} is today", { name: race.name })
    : n === 1
      ? t("{name} in {n} day", { name: race.name, n: number(n) })
      : t("{name} in {n} days", { name: race.name, n: number(n) });
  return phaseLabel ? `${raceBit} · ${phaseLabel}` : raceBit;
}

function tuneUpHtml(supporting) {
  const event = Array.isArray(supporting) ? supporting[0] : null;
  if (!event) return "";
  const name = event.name || event.title || "";
  const days = Number(event.days_to_go);
  if (!name || !Number.isFinite(days)) return "";
  const key = days === 1 ? "Tune-up: {name} in {n} day" : "Tune-up: {name} in {n} days";
  return `<p class="sub">${esc(t(key, { name, n: number(days) }))}</p>`;
}

function syncWarning(delivery) {
  if (!delivery || failed(delivery)) return "";
  if (delivery.activity_sync === "failed") {
    return `<p class="notice error">${esc(t("A workout did not arrive. The list shows what is already here."))}</p>`;
  }
  const late = (delivery.sources || []).filter((row) => {
    if (!row.last_collected_at) return false;
    return Date.now() - new Date(row.last_collected_at).getTime() > 24 * 60 * 60 * 1000;
  });
  if (!late.length) return "";
  const names = late.map((row) => sourceName(row.source)).join(", ");
  return `<p class="notice error">${esc(t("Sync is late: {sources}.", { sources: names }))}</p>`;
}

// The advice tile closed: the advice itself, else what is planned.
function adviceLine(advice, sessions) {
  if (advice && !failed(advice) && advice.advice) return advice.advice;
  return dayPlanLine(sessions || [], []);
}

// Another day's plan tile closed: what was planned, else what was done.
function dayPlanLine(sessions, activities) {
  const planned = (sessions || []).map((x) => x.title || sportName(x.sport)).filter(Boolean);
  if (planned.length) return planned.join(" + ");
  const done = (activities || []).filter((a) => !a.part_of).map(activityTitle);
  return done.length ? done.join(" + ") : t("Nothing planned for this day.");
}

// The day's advice (#89): the AI coach's when valid, else the fixed rules' with the reason.
function todayAdviceHtml(d, refresh = false) {
  if (failed(d.advice) || !d.advice) return errorHtml();
  return adviceHtml(d.advice, { refresh });
}

// The night's sleep check (#53, #100): VibeSynergy checks every night and says when the
// measurement may be off, with the reason. The athlete decides last: "yes, incomplete" keeps
// the night out of the advice, "no, it's right" lets it count; both can be undone.
export function sleepCheckHtml(verdict) {
  const check = verdict && !failed(verdict) ? verdict.sleep_check : null;
  if (!check) return "";
  const undo = `<button class="linkish" type="button" data-sleep-incomplete="null">${esc(t("Undo"))}</button>`;
  if (check.override === "incomplete") {
    const effect = check.effect ? ` ${esc(check.effect)}` : "";
    return `<p class="sub sleep-check" data-sleep-check>${esc(t("You marked last night's sleep as incomplete."))}${effect} ${undo}</p>`;
  }
  if (check.override === "ok") {
    return `<p class="sub sleep-check" data-sleep-check>${esc(t("You said last night's sleep was measured right, so it counts as measured."))} ${undo}</p>`;
  }
  const why = (check.reasons || []).join("; ");
  const head = check.headline ? `<strong>${esc(check.headline)}</strong>${why ? `: ${esc(why)}` : ""}.` : esc(why);
  const effect = check.effect
    ? ` ${esc(check.effect)}`
    : check.state === "suspect" ? ` ${esc(t("It still counts for now."))}` : "";
  return `<div class="notice sleep-check" data-sleep-check role="group" aria-label="${esc(t("Sleep check"))}"><p>${head}${effect}</p><p>${esc(t("Is that right?"))}</p><div class="actions"><button class="btn" type="button" data-sleep-incomplete="true">${esc(t("Yes, incomplete"))}</button> <button class="btn" type="button" data-sleep-incomplete="false">${esc(t("No, it's right"))}</button></div></div>`;
}

function bindSleepCheck(view, date, ctx) {
  for (const button of view.querySelectorAll("[data-sleep-incomplete]")) {
    button.addEventListener("click", async () => {
      button.disabled = true;
      try {
        await post("diary/sleep-incomplete", { date, incomplete: JSON.parse(button.dataset.sleepIncomplete) });
        if (!ctx.stale()) await render(view, ctx);
      } catch {
        button.disabled = false;
      }
    });
  }
}

function fillCoaching(host, dashboardData, todayReply, yesterdayReply, stale) {
  if (!host?.isConnected || stale()) return;
  if (!todayReply?.ok) {
    host.innerHTML = "";
    return;
  }
  const plan = dashboardCoachingPlan(todayReply.data, yesterdayReply?.ok ? yesterdayReply.data : {});
  // The advice above is the one source (#89). The coach's message that is that advice is
  // not repeated below it; another one (this evening's review, say) still is.
  const shown = dashboardData.advice?.source === "ai" ? dashboardData.advice.entry?.id : null;
  if (shown && plan.primary?.entry?.advice?.id === shown) {
    if (!plan.secondary) {
      host.innerHTML = "";
      return;
    }
    plan.primary = plan.secondary;
    plan.secondary = null;
  }
  if (shown && plan.secondary?.entry?.advice?.id === shown) plan.secondary = null;
  if (plan.empty && !plan.safetyText) {
    host.innerHTML = "";
    return;
  }
  host.innerHTML = dashboardCoachingHtml(plan);
}

// The parts' titles as one name, a prefix they share said once (#76), as the calendar does.
function combinedTitle(titles) {
  const found = titles.map((x) => /^(.+?(?::|\s[-–]))\s+/.exec(x));
  const heads = new Set(found.map((m) => m && m[1].toLowerCase()));
  if (titles.length > 1 && found.every(Boolean) && heads.size === 1) {
    return `${found[0][1]} ${titles.map((x, i) => x.slice(found[i][0].length)).join(" + ")}`;
  }
  return titles.join(" + ");
}

// Why a session is "changed", and the Gepland/Gedaan lines (#103, #116): plan_lines.js.
export { deviationText };

// Only VibeSynergy's own plan: Garmin workouts that are not its own are not shown (#153).
export function planHtml(sessions, shared) {
  if (sessions === null) return errorHtml();
  // A planned multisport (#74): the sessions linked by their slot in order (a triathlon, a
  // duathlon, a brick), else a brick run and the ride with it, as one multisport entry.
  const list = sessions || [];
  const groups = {};
  list.forEach((x) => {
    const part = (x.extra || {}).multi_part;
    if (part) (groups[part[0]] = groups[part[0]] || []).push([part[1], x]);
  });
  const linked = Object.values(groups).filter((g) => g.length >= 2)
    .map((g) => g.sort((a, b) => a[0] - b[0]).map(([, x]) => x));
  const inLinked = new Set(linked.flat());
  const isBrickRun = (x) => !inLinked.has(x) && sportKey(x.sport) === "run" && ((x.extra || {}).brick_part === "loop" || /brick/i.test(x.title || ""));
  const run = list.find(isBrickRun);
  const rides = list.filter((x) => !inLinked.has(x) && sportKey(x.sport) === "bike");
  const ride = run && (rides.find((x) => (x.extra || {}).brick_part === "fiets") || rides[0]);
  if (run && ride) linked.push([ride, run]);
  const one = (session) => {
    const title = session.title || sportName(session.sport) || t("Workout");
    const [tone, label] = CHIP[session.status] || ["", ""];
    const word = label ? statusWord(session.status, session.comparison, t(label)) : "";
    const chip = word && session.status !== "upcoming" && session.status !== "today"
      ? ` <span class="chip ${tone}">${esc(word)}</span>`
      : "";
    const id = session.done_by?.[0]?.id;
    const link = id && (!shared || shared.has("activities"))
      ? ` · <a href="#/activity/${encodeURIComponent(id)}">${t("Open activity")}</a>`
      : "";
    // Done or changed: what was planned and what was done, two short lines; "changed"
    // says why on top (#103, #116), so it is clear without opening it.
    const reason = planLinesHtml({
      title,
      sport: session.sport,
      status: session.status,
      comparison: session.comparison,
      deviation: session.deviation,
      actual: session.done_by?.[0],
    });
    // Click a planned workout to open what it is, as in "This week" (18-11-2026).
    if (session.description) {
      return `<li><details class="collapsible wp-details dash-workout" name="dash-workouts"><summary>${withSportIcon(session.sport, esc(title))}${chip} ${summarySpan(workoutLine(session.description))}</summary>${workoutHtml(session.description)}</details>${reason}${link ? `<span class="sub">${link.slice(3)}</span>` : ""}</li>`;
    }
    return `<li>${withSportIcon(session.sport, esc(title))}${chip}${link}${reason}</li>`;
  };
  const parts = new Set(linked.flat());
  const multi = linked.map((g) => `<li>${withSportIcon("brick", esc(combinedTitle(g.map((x) => x.title || ""))))} <span class="sub">${esc(t("Multisport"))}</span><ul class="trends done-parts">${g.map(one).join("")}</ul></li>`).join("");
  const rows = multi + list.filter((x) => !parts.has(x)).map(one).join("");
  return rows
    ? `<h3>${t("Planned")}</h3><ul class="trends">${rows}</ul>`
    : `<p class="sub">${t("Nothing planned for this day.")}</p>`;
}

function activityTitle(activity) {
  const sport = sportName(activity.sport);
  const given = String(activity.name || "").trim();
  const raw = String(activity.sport || "").replaceAll("_", " ").trim();
  const named = given
    && given.localeCompare(sport, undefined, { sensitivity: "base" }) !== 0
    && given.localeCompare(raw, undefined, { sensitivity: "base" }) !== 0;
  if (named) return given;
  const seconds = isNum(activity.moving_s) ? activity.moving_s : activity.elapsed_s;
  const parts = [sport];
  if (isNum(seconds) && seconds > 0) parts.push(compactDuration(seconds));
  if (isNum(activity.distance_m) && activity.distance_m > 0) {
    parts.push(`${number(activity.distance_m / 1000, 1)} km`);
  }
  return parts.join(" · ");
}

function compactDuration(seconds) {
  const total = Math.round(seconds / 60);
  const hours = Math.floor(total / 60);
  const minutes = total % 60;
  if (!hours) return t("{m} min", { m: minutes });
  return t("{h} h {m}", { h: hours, m: String(minutes).padStart(2, "0") });
}

// Done: each activity with its RPE and Feel. Today you can fill in what no platform
// has; a past day and a shared view only show what is there.
function completedHtml(activities, block, shared, { editable = false } = {}) {
  if (block && failed(block)) return "";
  const all = activities || [];
  if (!all.length) return "";
  // A multisport is one entry with its parts inside.
  const byId = new Map(all.map((a) => [a.group_id, a]));
  const items = all.filter((a) => !(a.part_of && byId.has(a.part_of)));
  const one = (activity, index) => {
    const id = activity.sources?.[0] ?? activity.group_id;
    const name = activityTitle(activity);
    const href = `#/activity/${encodeURIComponent(id)}`;
    const label = shared && !shared.has("activities") ? esc(name) : `<a href="${esc(href)}">${esc(name)}</a>`;
    const effort = shared ? "" : effortHtml(activity.effort, `done-${index}`, { readOnly: !editable });
    const parts = (activity.parts || []).map((pid) => byId.get(pid)).filter(Boolean);
    const inner = parts.length
      ? `<details class="collapsible" open><summary>${esc(t("Multisport"))} · ${esc(t("{n} parts", { n: parts.length }))}</summary><ul class="done-list done-parts">${parts.map((part, k) => one(part, `${index}-${k}`)).join("")}</ul></details>`
      : "";
    return `<li>${label}${effort ? `<div data-effort-host data-effort-id="${esc(id)}" data-effort-key="done-${index}">${effort}</div>` : ""}${inner}</li>`;
  };
  const rows = items.map((activity, index) => one(activity, index)).join("");
  return `<h3>${t("Done")}</h3><ul class="done-list">${rows}</ul>`;
}

function bindDoneEffort(view) {
  for (const host of view.querySelectorAll("[data-effort-host]")) {
    bindEffort(host, host.dataset.effortId);
  }
}

function complaintPain(injury) {
  return isNum(injury.latest_pain) ? t("pain {n}/10", { n: number(injury.latest_pain) }) : t("no pain logged");
}

// Closed: each open complaint with its last pain.
function complaintsLine(injuries) {
  if (failed(injuries) || !injuries?.length) return "";
  return injuries.map((injury) => `${injury.title} · ${complaintPain(injury)}`).join(", ");
}

function complaintsHtml(injuries) {
  if (failed(injuries)) return errorHtml();
  if (!injuries?.length) return "";
  const rows = injuries.map((injury) => {
    const rising = (injury.flags || []).some((flag) => flag.rule === "worsening");
    const pain = complaintPain(injury);
    const trend = rising ? ` · ${t("rising")}` : "";
    const options = Array.from({ length: 11 }, (_, n) => `<option value="${n}">${n}</option>`).join("");
    return `<li><span>${esc(injury.title)} · ${esc(pain)}${esc(trend)}</span>
      <label class="sub">${t("Pain today")} <select class="btn" data-pain="${esc(injury.id)}"><option value="">–</option>${options}</select></label></li>`;
  }).join("");
  return `<ul class="trends dash-complaints-list">${rows}</ul>`;
}

function bindComplaints(view, ctx) {
  const { stale } = ctx;
  for (const select of view.querySelectorAll("[data-pain]")) {
    select.addEventListener("change", async () => {
      if (select.value === "") return;
      try {
        await post("diary/injury", { injury_id: select.dataset.pain, pain: Number(select.value) });
        if (!stale()) render(view, ctx);
      } catch (error) {
        select.insertAdjacentHTML("afterend", `<span class="error-text">${esc(error.message)}</span>`);
      }
    });
  }
}

function recoveryHtml(recovery, verdict = null) {
  if (failed(recovery)) return errorHtml();
  const rows = RECOVERY_ROWS.map(([metric, label]) => {
    const block = recovery?.[metric];
    if (!block) return "";
    const meaning = recoveryMeaning(metric, block);
    return `<tr><th scope="row"><a href="#/metrics?m=${encodeURIComponent(metric)}">${t(label)}</a></th>
      <td><span class="chip ${meaning.tone}">${esc(meaning.text)}</span></td></tr>`;
  }).join("");
  // Open: the summary, the three signs against your usual; form has a tile of its own (#247).
  const body = rows
    ? `<div class="table-wrap"><table aria-label="${esc(t("Recovery"))}"><tbody>${rows}</tbody></table></div>`
    : `<div class="empty">${t("No recovery data today yet.")}</div>`;
  return `${rows ? `<p class="dash-recovery-summary">${esc(recoverySummary(recovery, verdict))}</p>` : ""}${body}`;
}

// Closed: the summary sentence, or that there is nothing yet.
function recoveryLine(recovery, verdict) {
  if (failed(recovery)) return t("This part could not load");
  return RECOVERY_ROWS.some(([metric]) => recovery?.[metric]) ? recoverySummary(recovery, verdict) : t("No recovery data today yet.");
}

function recoverySummary(recovery, verdict) {
  const shown = RECOVERY_ROWS.map(([metric]) => [metric, recovery?.[metric]]).filter(([, block]) => block);
  const off = shown.filter(([metric, block]) => recoveryMeaning(metric, block).tone === "warning").length;
  const level = verdict && !failed(verdict) ? verdict.level : "amber";
  return recoverySummaryText(off, shown.length, level);
}

function recoveryMeaning(metric, block) {
  const rounded = (value) => Math.round(value * 10) / 10;
  const value = rounded(block.value);
  const known = isNum(block.baseline_std);
  const low = known ? rounded(block.baseline_mean - block.baseline_std) : null;
  const high = known ? rounded(block.baseline_mean + block.baseline_std) : null;
  const below = known && value < low;
  const above = known && value > high;
  if (metric === "sleep.duration") {
    const time = hoursMinutes(block.value);
    if (below) return { tone: "warning", text: t("short ({time})", { time }) };
    if (above) return { tone: "", text: t("long ({time})", { time }) };
    return { tone: "", text: t("normal") };
  }
  if (metric === "hr.resting") {
    if (above) return { tone: "warning", text: t("higher than usual") };
    if (below) return { tone: "", text: t("lower than usual") };
    return { tone: "", text: t("normal") };
  }
  if (below) return { tone: "warning", text: t("below your usual") };
  if (above) return { tone: "", text: t("above your usual") };
  return { tone: "", text: t("normal") };
}

// This week closed (#247): with a plan, the one sentence on how the week goes; without one,
// the time and distance so far.
function weekLine(week, progress) {
  if (failed(week)) return t("This part could not load");
  if (progress && !failed(progress) && progress.has_plan) return weekSummary(progress);
  const actual = week?.actual || week?.this || {};
  return `${hoursMinutes(actual.moving_s || 0)} · ${km(actual.distance_m || 0)}`;
}

// This week open (#247): the sentence and a bar per sport, the day strip, the sessions, a new
// record and the way to the week in Plan → Calendar (#424).
function weekHtml(week, today, progress, shared) {
  if (failed(week)) return errorHtml();
  const records = `<div class="dash-week-records" data-week-records hidden></div>`;
  const link = !shared || shared.has("schedule") ? `<p class="sub"><a href="#/schedule?view=week">${t("This week in the calendar")}</a></p>` : "";
  // With a plan this week: per sport, goal against done and what is still planned.
  if (progress && !failed(progress) && progress.has_plan) {
    return `${weekProgressHtml(progress, { linkActivities: !shared || shared.has("activities") })}
      ${weekStripHtml(week, today)}
      ${records}${link}`;
  }
  const actual = week?.actual || week?.this || {};
  const target = week?.target || week?.usual_week || {};
  // Without a target (a plan with no distance, a first week) there is nothing to fill:
  // show what was done, not a bar against zero.
  // A sport's bar takes the sport's colour and icon; the name is always written.
  const bar = (label, now, goal, fmt, sport = null) => {
    const key = sport === null ? "" : sportKey(sport);
    const attrs = key ? ` data-sport="${key}"` : "";
    const name = key ? `<span class="sport-icon">${sportIcon(key)}</span>${esc(label)}` : esc(label);
    if (!goal) {
      return `<div class="zone"${attrs}><span class="zlabel">${name}</span><span></span>
      <span class="zvalue">${esc(fmt(now))}</span></div>`;
    }
    const pct = Math.min(100, (now / goal) * 100);
    const fill = key ? "" : ";background:var(--s1)";
    return `<div class="zone"${attrs}><span class="zlabel">${name}</span>
      <span class="ztrack"><span style="width:${pct}%${fill}"></span></span>
      <span class="zvalue">${esc(fmt(now))} <span class="muted">${esc(t("of {total}", { total: fmt(goal) }))}</span></span></div>`;
  };
  // The plan's weekly time per sport, when it has one, says more than one total.
  const targets = week?.targets || [];
  const rows = targets.length
    ? targets.map((goal) => bar(sportName(goal.sport), goal.done_s || 0, goal.planned_s || 0, (value) => hoursMinutes(value), goal.sport || "")).join("")
    : `${bar(t("Distance"), actual.distance_m || 0, target.distance_m || 0, (value) => km(value))}
      ${bar(t("Time"), actual.moving_s || 0, target.moving_s || 0, (value) => hoursMinutes(value))}
      ${bar(t("Climb"), actual.ascent_m || 0, target.ascent_m || 0, (value) => `${number(value)} m`)}`;
  const against = week?.compare === "plan" ? t("Against your plan.") : t("Against your usual week.");
  const note = week?.note?.title ? ` ${esc(week.note.title)}` : "";
  return `<p class="sub">${esc(against)}${note}</p>
    <div class="zones">${rows}</div>
    ${weekStripHtml(week, today)}
    ${records}${link}`;
}

// Monday to Sunday as links to each day, with what the plan says about it.
function weekStripHtml(week, today) {
  if (!week?.start) return "";
  const chips = Object.fromEntries((week.chips || []).map((chip) => [chip.date, chip]));
  const days = Array.from({ length: 7 }, (_, offset) => addDays(week.start, offset)).map((date) => {
    const chip = chips[date];
    const [tone, label] = chip ? CHIP[chip.status] || ["", ""] : ["", ""];
    const mark = chip ? CHIP_MARK[chip.status] || "" : "";
    const word = label ? t(label) : "";
    const name = [longDate(date), chip?.title, word].filter(Boolean).join(", ");
    const current = date === today ? ' aria-current="date"' : "";
    return `<li><a class="week-day ${tone}" href="${dayHref(date, today)}"${current} aria-label="${esc(name)}" title="${esc(name)}"><span aria-hidden="true">${esc(weekday(date))}</span><span class="week-day-mark" aria-hidden="true">${esc(mark || (chip ? "•" : ""))}</span></a></li>`;
  }).join("");
  return `<nav aria-label="${esc(t("Days this week"))}"><ul class="week-strip">${days}</ul></nav>`;
}
