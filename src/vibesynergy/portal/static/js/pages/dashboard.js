// The start page, Vandaag (#/dashboard, #/dashboard/<date>; #247 phase 2): tiles for the
// advice and the plan, the check-in, recovery, form, the week, what is coming up, the day in
// numbers and complaints, which you can reorder and hide. Each tile is one row of an
// accordion (dash_tile.js, #168): closed, its title and one line of key figures; one open at
// a time, today's advice when the page opens.
// #/today and #/day/<date> land here (#/calendar opens Plan → Calendar, #/diary Today → Diary).
import { mountReadyWeek } from "../ready_week.js";
import { mountSeasonChart } from "../season_chart_load.js";
import { summarySpan, workoutLine } from "../accordion.js";
import { captureViewState, restoreViewState } from "../refresh_state.js";
import { get, post, prefs as loadAllPrefs } from "../api.js";
import { phaseText } from "../plan_phase.js";
import { RECOVERY_ROWS, recoveryMeaning, recoverySummaryText } from "../recovery_summary.js";
import { dashboardCoachingHtml, dashboardCoachingPlan, dayCoachingHtml } from "../daily_review.js";
import { adviceHtml, adviceLevel, bindAdviceRefresh, tomorrowAdviceHtml } from "../daily_advice.js";
import { addDays, esc, hoursMinutes, isNum, km, longDate, mondayOf, number, sourceName, sportName } from "../format.js";
import { bindEffort, effortHtml } from "../effort.js";
import { N, t } from "../i18n.js";
import { weekRecords } from "../bests_block.js";
import { formTileEmpty, formTileHtml, formTileLine, mountFormTileChart } from "../form_block.js";
import { deviationText, planLinesHtml, statusWord } from "../plan_lines.js";
import { checkinComplete, checkinLine, mountQuickLog } from "../quicklog.js";
import { keyIcon, twiceIcon } from "../calendar_icons.js";
import { sportKey, withSportIcon } from "../symbols.js";
import { bindWeekView, conclusionText, dayViewHref, loadWeek } from "../week_view.js";
import { offerKeptItem, openItemSheet } from "../calendar_item.js";
import { dayJournalHtml, dayLineText, emptyDayBlocks, measurementsHtml, mountDayDetails, settleDayDetails } from "./day.js";
import { mountArrange, mountNextWorkout, mountUpcoming } from "../start_blocks.js";
import { bindTiles, currentTile, openTileId, setTileLine, tileHtml } from "../dash_tile.js";
import { allRated, bindInjuryTiles, injuryTilesHtml, redrawInjuryTiles, sayOnTile } from "../injury_tiles.js";
import { arrangedBlocks, columnSplit } from "../start_layout.js";
import { bindSetupGuide, setupGuideHtml } from "../setup_guide.js";
import { titleOf, trendHtml } from "../complaint_parts.js";
import { groupWaitingHtml } from "../group_training.js";
import { bindAskSteps, bindWatchRetry } from "../garmin_watch.js";
import { weatherHtml } from "../weather_day.js";
import { plainName } from "../workout_read.js";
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
const TRAINING = new Set(["workout", "plan_workout"]);

const COACHING_TIMEOUT_MS = 15000;

// The first sentence of a conclusion: "Behind schedule." out of "Behind schedule. You did ...".
const firstSentence = (text) => String(text || "").split(/(?<=\.)\s/)[0];

function errorHtml() {
  return `<p class="notice error">${esc(t("This part could not load"))} · <button type="button" class="btn" data-block-retry>${t("Retry")}</button></p>`;
}

function failed(block) {
  return Boolean(block && block.error);
}

async function fetchDailyCoaching(date) {
  try {
    const row = await get("daily-coaching", { date, days_only: true }, { timeoutMs: COACHING_TIMEOUT_MS });
    return { ok: true, data: row.data };
  } catch {
    return { ok: false };
  }
}

const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/;

function dayHref(date, today) {
  return date === today ? "#/dashboard" : `#/dashboard/${date}`;
}

/** After a week of walking and running: go on, again or a week back. */
async function askReadyWeek(view, stale, changed) {
  const host = view.querySelector("[data-ready-week]");
  if (host) await mountReadyWeek(host, { stale, changed });
}

export async function render(view, { args, query, meta, stale }) {
  const today = meta.data.today;
  // Any day opens: a past one with what happened, a coming one with what is planned (#8).
  const date = args?.[0] && ISO_DAY.test(args[0]) ? args[0] : today;
  const isToday = date === today;
  const isFuture = date > today;
  const share = meta.data.share ? new Set(meta.data.share.pages) : null;
  const can = (...pages) => !share || pages.some((page) => share.has(page));
  // A coming day is the calendar's Day view (#466, choice 4a); today stays the start page. A
  // shared view without the calendar keeps this page for it.
  if (isFuture && can("schedule")) {
    location.replace(dayViewHref(date));
    return;
  }
  const showBoard = isToday && can("dashboard");
  const showDay = can("today", "day");
  const showMeasured = showDay && !isFuture; // nothing measured yet on a coming day
  const timelinePromise = showMeasured ? get("day", { date }) : null; // slower: drawn when it arrives
  timelinePromise?.catch(() => {}); // reported where it is drawn
  // The races and events a "calendar" link shares; the full calendar and the board have them.
  const showEvents = Boolean(share?.has("calendar")) && isToday && !showBoard && !share.has("schedule");
  const [boardReply, dayReply, prefs, setup, eventsReply] = await Promise.all([
    showBoard ? get("dashboard") : null,
    showDay ? get("today", { date }) : null,
    // Tile order, hidden and folded tiles; a shared view has no prefs and gets the defaults.
    share ? {} : loadAllPrefs().then((reply) => reply.data || {}, () => ({})),
    // The "Get started" guide: only for the owner, on today's page.
    !share && isToday ? get("setup").then((reply) => reply.data, () => null) : null,
    showEvents ? get("calendar", { from: today, to: addDays(today, 365) }) : null,
  ]);
  if (stale()) return;
  document.title = `${isToday ? t("Today") : longDate(date)} · VibeSynergy`;
  const d = boardReply?.data || { date };
  const zone = (boardReply || dayReply)?.meta?.timezone;
  const viewState = captureViewState(view);
  // The tile that was open on this page before a redraw stays open (undefined: first draw).
  const previousTile = currentTile(view);

  // On a phone the guide waits behind its heading, so today's advice stays on the first
  // screen; nothing connected yet, it is open.
  const narrow = window.matchMedia?.("(max-width: 600px)").matches;
  const guide = setupGuideHtml(setup, { open: !narrow || Boolean(d.onboarding) });
  const canDiary = isToday && (!share || (share.has("diary") && meta.data.share.can_write));
  const filled = canDiary && checkinComplete(dayReply?.data.day?.journal?.checkin);
  if (d.onboarding || (d.nothing_measured && setup && !setup.steps.source && !filled && !d.injuries?.length)) {
    // Nothing connected and nothing measured yet: the check-in and the next workout work
    // without a source, so they come first; the steps to set up follow. After the check-in,
    // or once a complaint is open, the page shows the advice that goes with it.
    view.innerHTML = `
      ${headerHtml(d, zone, { date, today, showBoard: false })}
      <div class="first-days" data-first-days>
      ${share || !isToday ? "" : "<div data-ready-week hidden></div>"}
      ${canDiary ? `<section class="card dash-checkin" aria-labelledby="dash-checkin-title"><h2 id="dash-checkin-title">${esc(t("How do you feel?"))}</h2>
        <p class="sub">${esc(t("A few taps, then the advice fits today."))}</p><div data-dash-checkin></div></section>` : ""}
      <div data-next-workout hidden></div>
      ${guide || `<section class="card" aria-labelledby="dash-connect-title">
        <h2 id="dash-connect-title">${t("Connect Garmin")}</h2>
        <p>${t("Connect Garmin to see what to do today.")}</p>
        <p><a class="btn primary" href="#/settings/data/sources">${t("Connect Garmin")}</a></p>
      </section>`}</div>`;
    bindSetupGuide(view, () => !stale() && render(view, { args, query, meta, stale }));
    bindDayPicker(view, today);
    const host = view.querySelector("[data-dash-checkin]");
    const goOn = async () => {
      if (stale()) return;
      await render(view, { args, query, meta, stale });
      if (!stale()) view.querySelector('[data-tile="advice"] > summary')?.focus();
    };
    if (host) mountQuickLog(host, meta, stale, { variant: "dashboard", onCheckedIn: goOn, onInjuries: (found) => found.some((x) => x.status !== "resolved") && goOn() });
    const next = () => mountNextWorkout(view.querySelector("[data-next-workout]"), { today, stale });
    await Promise.all([askReadyWeek(view, stale, next), next()]);
    restoreViewState(view, viewState);
    return;
  }

  const complaints = showBoard ? complaintsHtml(d.injuries) : "";
  const day = dayReply?.data.day;
  const journal = day ? dayJournalHtml(day.journal, { checkin: !isToday, injuries: !isToday, linkActivities: can("activities") }) : "";
  const measured = showMeasured && day ? measurementsHtml(day.body_measurements || [], meta.data.metrics, dayReply.meta.timezone) : "";
  // Filled in for today, the check-in moves to the bottom (02-12-2026).
  const checkedIn = canDiary && checkinComplete(day?.journal?.checkin);
  // Open complaints are tiles next to the check-in, to rate today (#911); a view that may not
  // write shows them in one closed tile. The two move down together, once nothing is left to ask.
  const rateComplaints = Boolean(canDiary && complaints) && !failed(d.injuries);
  const layout = (saved) => {
    const asks = rateComplaints && !saved.dashboard_hidden?.includes?.("complaints") && !allRated(d.injuries, today);
    return { checkedIn: checkedIn && !asks, rateComplaints };
  };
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
            ${!failed(d.plan) && !d.plan?.today?.length ? "<div data-next-workout hidden></div>" : ""}
            ${completedHtml(d.completed?.activities, d.completed, share, { editable: true })}
          </div>
          ${share || failed(d.group_trainings) ? "" : groupWaitingHtml(d.group_trainings)}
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
    // Ahead (#463): this week (#424 phase c: the calendar's week view, compact, with the way
    // to the full calendar and a new record of this week) and what comes after the week, in
    // one tile. Closed, its line is the week's status and the next day with something planned.
    html.ahead = tileHtml({
      id: "ahead",
      title: t("Ahead"),
      titleId: "dash-ahead-title",
      className: "dash-week dash-upcoming-card",
      line: t("Loading…"),
      body: `${can("schedule") ? `<p class="wv-cal-link"><a href="#/schedule?view=week">${esc(t("Calendar"))} <span aria-hidden="true">›</span></a></p>` : ""}
        <div data-week-host><p class="sub" role="status">${esc(t("Loading…"))}</p></div>
        <div class="dash-week-records" data-week-records hidden></div>
        <div class="dash-after" data-upcoming hidden></div>
        ${share ? "" : `<div data-season-host></div>`}`,
    });
  }
  // Today's numbers are under Health → Recovery & sleep (the day in numbers); the tile stays
  // for another day's page.
  if (dayReply && !isToday) html.day = dayTileHtml({ isToday, showMeasured, journal, measured, line: showMeasured ? dayLineText(dayReply, meta.data.metrics, day.journal?.notes?.length || 0) : "" });
  if (rateComplaints) html.complaints = injuryTilesHtml(d.injuries, today);
  else if (complaints) html.complaints = tileHtml({ id: "complaints", title: t("Complaints"), titleId: "dash-complaints-title", className: "dash-complaints", line: complaintsLine(d.injuries), body: complaints });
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
  const blocks = arrangedBlocks(prefs, Object.keys(html), empty, layout(prefs));
  const shownIds = new Set(blocks.filter((block) => !block.hidden && !block.noData).map((block) => block.id));
  const canArrange = !share;
  const openTile = openTileId({ section: query?.get?.("section"), previous: previousTile, shown: [...shownIds] });
  view.innerHTML = `
    ${headerHtml(d, zone, { date, today, showBoard })}
    ${share || !isToday ? "" : "<div data-ready-week hidden></div>"}
    <div class="dash-blocks" data-dash-blocks>${showEvents && !Object.keys(html).length ? "" : layoutHtml(blocks, html, share)}</div>
    ${showEvents ? sharedEventsHtml(eventsReply.data.events) : ""}
    ${narrow ? "" : guide}
    <p class="sub dash-nodata" data-dash-nodata hidden></p>
    ${canArrange ? `<div class="dash-arrange-foot">
      <button class="btn" type="button" data-arrange-toggle aria-controls="dash-arrange" aria-expanded="${arrangeOpen}">${t("Arrange the start page")}</button>
      <section class="card dash-arrange" id="dash-arrange" aria-labelledby="dash-arrange-title"${arrangeOpen ? "" : " hidden"}></section>
    </div>` : ""}`;
  balanceColumns(view);

  bindAdviceRefresh(view, { stale, done: () => (stale() ? null : render(view, { args, query, meta, stale })) });
  bindSleepCheck(view, date, { args, query, meta, stale });
  bindDayPicker(view, today);
  if (!share) offerKeptItem(view, { here: true, done: () => !stale() && render(view, { args, query, meta, stale }), before: view.querySelector("[data-dash-blocks]") });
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
    // The weeks around now (#1191), read when the tile opens: Today itself waits for nothing.
    if (id === "ahead" && !share) mountSeasonChart(view.querySelector("[data-season-host]"), { view: "near", around: mondayOf(today), before: 2, after: 5, calendar: can("schedule"), tools: false }, stale);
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
  if (canArrange) bindArrange(view, { blocks, prefs, empty, layout, noData, ctx: { args, query, meta, stale } });
  const checkin = view.querySelector("[data-dash-checkin]");
  const injuryTiles = view.querySelector("[data-injury-tiles]");
  if (injuryTiles) bindInjuryTiles(injuryTiles, d.injuries, today, stale);
  if (checkin) {
    // What the say-it box logged shows at once. The first complaint brings its own block, so
    // the page is drawn again; after that only the tiles are (none when they are hidden).
    const onInjuries = async (injuries) => {
      const open = injuries.filter((item) => item.status !== "resolved");
      if (showBoard && !complaints && open.length) {
        await render(view, { args, query, meta, stale });
        if (!stale()) for (const item of open) sayOnTile(String(item.id), t("Saved."));
        return;
      }
      const host = view.querySelector("[data-injury-tiles]");
      if (host) redrawInjuryTiles(host, injuries, today, stale);
    };
    mountQuickLog(checkin, meta, stale, { variant: "dashboard", onInjuries });
  }
  bindDoneEffort(view);
  if (shownIds.has("advice") && showBoard && can("coach")) {
    const coachingHost = view.querySelector("[data-dash-coaching]");
    fetchDailyCoaching(d.date).then((reply) => fillCoaching(coachingHost, d, reply, stale));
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
  // Nothing planned today: the next workout, whenever it is.
  let ahead7 = null; // one request for both blocks that look ahead
  const loadUpcoming = () => (ahead7 ??= get("upcoming"));
  const nextHost = view.querySelector("[data-next-workout]");
  const drawNext = () => nextHost && mountNextWorkout(nextHost, { today, stale, card: false, load: loadUpcoming });
  const work = [drawNext()];
  // This week: the week view (#424 phase c), with the watch check and a group training
  // waiting for you in it.
  const weekHost = view.querySelector("[data-week-host]");
  // The Ahead tile's closed line: the week's status, then the next day with something planned.
  const ahead = { week: "", next: "" };
  const aheadLine = () => setTileLine(view, "ahead", { text: [ahead.week, ahead.next].filter(Boolean).join(" · ") || t("Loading…") });
  if (weekHost) {
    work.push(
      loadWeek(today).then((week) => {
        if (stale() || !weekHost.isConnected) return;
        bindWeekView(weekHost, week, { today, compact: true, canEdit: !share, dayLinks: can("schedule") }, {
          onDraw: () => {
            bindAskSteps(weekHost);
            bindWatchRetry(weekHost);
          },
        });
        ahead.week = firstSentence(conclusionText(week.progress)) || doneLine(week.data);
        aheadLine();
        if (!share) {
          weekHost.addEventListener("click", (event) => {
            const button = event.target.closest("[data-item-open]");
            if (button) openItemSheet({ id: button.dataset.itemOpen, opener: button, done: () => !stale() && render(view, { args, query, meta, stale }) });
          });
        }
      }, () => {
        if (!stale() && weekHost.isConnected) weekHost.innerHTML = errorHtml();
        ahead.week = t("This part could not load");
        aheadLine();
      }),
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
        if (!stale()) settleDayDetails(view, result);
      }),
    );
  }
  const upcoming = view.querySelector("[data-upcoming]");
  const drawUpcoming = () => {
    if (!upcoming) return;
    // What the week view does not show: the days after this week's Sunday.
    mountUpcoming(upcoming, { load: loadUpcoming, today, stale, linkActivities: can("activities"), skipToday: shownIds.has("advice") && showBoard, after: addDays(mondayOf(today), 6) })
      .then((line) => {
        if (stale()) return;
        ahead.next = line;
        aheadLine();
      });
  };
  drawUpcoming();
  work.push(askReadyWeek(view, stale, () => { // the plan ahead moved: read it again
    ahead7 = null;
    drawNext();
    drawUpcoming();
  }));
  const records = view.querySelector("[data-week-records]");
  if (records) work.push(mountWeekRecords(records, { today, stale, linkActivities: can("activities") }));
  await Promise.all(work);
  if (stale()) return;
  balanceColumns(view);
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
  const monday = mondayOf(today);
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
// The two columns are elements of their own (#1032), not CSS `columns`: Safari lays a long
// block in CSS columns out so slowly that every press on the page waits for it.
function flowHtml(pieces) {
  const split = Math.ceil(pieces.length / 2);
  return `<div class="dash-flow"><div class="dash-col">${pieces.slice(0, split).join("")}</div><div class="dash-col">${pieces.slice(split).join("")}</div></div>`;
}

// Share the blocks of each flow over its two columns by their height, in the same order. Done
// when the page is drawn and filled, not when a tile opens: that tile stays where it is.
function balanceColumns(root) {
  for (const flow of root.querySelectorAll(".dash-flow")) {
    const [first, second] = flow.children;
    if (flow.contains(document.activeElement)) continue; // moving a block would lose the focus
    const items = [...first.children, ...second.children];
    const split = columnSplit(items.map((el) => el.offsetHeight));
    if (split > first.children.length) first.append(...items.slice(first.children.length, split));
    else if (split < first.children.length) second.prepend(...items.slice(split, first.children.length));
  }
}

function layoutHtml(blocks, html, share = null) {
  let out = "";
  let flow = [];
  const close = () => {
    if (flow.length) out += flowHtml(flow);
    flow = [];
  };
  for (const block of blocks) {
    // Left out for lack of data: not drawn, named in the line below the tiles.
    if (block.hidden || block.noData || !html[block.id]) continue;
    const piece = `<div class="dash-block" data-block="${esc(block.id)}">${html[block.id]}</div>`;
    if (block.wide) {
      close();
      out += piece;
    } else {
      flow.push(piece);
    }
  }
  close();
  if (!out && share) return `<p class="empty">${esc(t("This shared view has nothing to show for this day."))}</p>`;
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
        flow.innerHTML = `<div class="dash-col"></div><div class="dash-col"></div>`;
        fragment.append(flow);
      }
      flow.firstElementChild.append(el);
    }
  }
  container.replaceChildren(fragment);
  balanceColumns(container);
  if (!container.children.length) container.innerHTML = `<p class="empty">${t("Every block is hidden. Choose Arrange the start page to show them again.")}</p>`;
}

function bindArrange(view, { blocks, prefs, empty, layout, noData, ctx }) {
  const panel = view.querySelector("#dash-arrange");
  const toggle = view.querySelector("[data-arrange-toggle]");
  const container = view.querySelector("[data-dash-blocks]");
  if (!panel || !toggle) return;
  const available = blocks.map((block) => block.id);
  mountArrange(panel, {
    blocks,
    prefs,
    onChange: (next, change) => {
      const arranged = arrangedBlocks(next, available, empty, layout(next));
      const missing = arranged.some((block) => !block.hidden && !block.noData && !container.querySelector(`[data-block="${block.id}"]`));
      // A tile shown again, or an empty one pinned, has to load: draw the page again, with
      // focus back where it was.
      if (missing || "dashboard_pinned" in (change?.changes || {})) {
        const active = document.activeElement;
        pendingFocus = active?.dataset?.show ? `#dash-arrange input[data-show="${active.dataset.show}"]` : "#dash-arrange [data-arrange-reset]";
        if (!ctx.stale()) render(view, ctx);
        return null;
      }
      relayout(container, arranged);
      paintNoData(view, arranged, noData);
      return arranged;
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

/** Behind a link that shares only the calendar: the coming year's races and events. */
export function sharedEventsHtml(events) {
  const rows = (events || []).map((e) => `<li><b>${esc(e.title)}</b> <span class="sub">${esc(longDate(e.date))}${e.is_race ? ` · ${esc(t("Race"))}` : ""}</span></li>`);
  return `<section class="card" aria-labelledby="shared-events-title" data-shared-events>
    <h2 id="shared-events-title">${esc(t("Races and events"))}</h2>
    ${rows.length ? `<ul class="plain">${rows.join("")}</ul>` : `<p class="empty">${esc(t("Nothing planned in the coming year."))}</p>`}
  </section>`;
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
  const phaseLabel = own ? phaseText(own) : phase ? t(PHASES[phase] || phase) : "";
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

function fillCoaching(host, dashboardData, reply, stale) {
  if (!host?.isConnected || stale()) return;
  if (!reply?.ok) {
    host.innerHTML = "";
    return;
  }
  const plan = dashboardCoachingPlan(reply.data);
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
    const title = plainName(session.title) || sportName(session.sport) || t("Workout");
    const [tone, label] = CHIP[session.status] || ["", ""];
    const word = label ? statusWord(session.status, session.comparison, t(label)) : "";
    const chip = word && session.status !== "upcoming" && session.status !== "today"
      ? ` <span class="chip ${tone}">${esc(word)}</span>`
      : "";
    const mark = keyIcon(session.key);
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
      return `<li><details class="collapsible wp-details dash-workout" name="dash-workouts"><summary>${withSportIcon(session.sport, esc(title))}${mark ? ` ${mark}` : ""}${chip} ${summarySpan(workoutLine(session.description, session.sport))}</summary>${workoutHtml(session.description, session.sport)}</details>${reason}${link ? `<span class="sub">${link.slice(3)}</span>` : ""}</li>`;
    }
    return `<li>${withSportIcon(session.sport, esc(title))}${mark ? ` ${mark}` : ""}${chip}${link}${reason}</li>`;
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
    parts.push(km(activity.distance_m, 1));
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
    return `<li>${label} ${twiceIcon(activity.recorded_twice)}${effort ? `<div data-effort-host data-effort-id="${esc(id)}" data-effort-key="done-${index}">${effort}</div>` : ""}${inner}</li>`;
  };
  const rows = items.map((activity, index) => one(activity, index)).join("");
  return `<h3>${t("Done")}</h3><ul class="done-list">${rows}</ul>`;
}

function bindDoneEffort(view) {
  for (const host of view.querySelectorAll("[data-effort-host]")) {
    bindEffort(host, host.dataset.effortId);
  }
}

// The same status line as Health → Complaints (#461): the trend as a quiet icon with its
// name, the latest score and what it means for training.

function complaintPain(injury) {
  if (injury.kind === "illness") return "";
  return isNum(injury.latest_pain) ? t("{n}/10", { n: number(injury.latest_pain) }) : t("no pain logged");
}

// Closed: each open complaint with its last pain.
function complaintsLine(injuries) {
  if (failed(injuries) || !injuries?.length) return "";
  return injuries.map((injury) => [titleOf(injury), complaintPain(injury)].filter(Boolean).join(" · ")).join(", ");
}

function complaintsHtml(injuries) {
  if (failed(injuries)) return errorHtml();
  if (!injuries?.length) return "";
  const rows = injuries.map((injury) => {
    const line = injury.status_line || {};
    const mark = line.trend ? ` ${trendHtml(line.trend)}` : "";
    const training = line.training ? `<span class="sub complaint-training">${esc(line.training)}</span>` : "";
    return `<li><span>${esc([titleOf(injury), complaintPain(injury)].filter(Boolean).join(" · "))}${mark}</span>${training}</li>`;
  }).join("");
  return `<ul class="trends dash-complaints-list">${rows}</ul><p class="sub"><a href="#/injuries">${esc(t("Tell the AI coach how you feel"))}</a></p>`;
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

// This week closed without a plan: the time done so far.
function doneLine(data) {
  const seconds = (data?.days || []).flatMap((day) => [...day.done, ...day.planned.flatMap((p) => p.done || [])])
    .reduce((sum, a) => sum + (isNum(a.moving_s) && !a.recorded_twice ? a.moving_s : 0), 0);
  return t("{time} done this week", { time: hoursMinutes(seconds) });
}
