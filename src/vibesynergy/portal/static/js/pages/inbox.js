// Waiting for you: the proposals only you can take or leave, then notices about
// what went wrong or needs attention, and what changed per version (#140). Each line links to the page where it is handled; once handled there it leaves
// this list by itself.
import { shortText, summarySpan } from "../accordion.js";
import { get, post } from "../api.js";
import { thresholdText } from "../purpose_mark.js";
import { dayDateTime, esc, longDate, number } from "../format.js";
import { N, t } from "../i18n.js";
import { fallbackHtml } from "../model_fallback.js";
import { bindGroupTrainings, groupMarksHtml, groupWhen } from "../group_training.js";
import { adjustLines, planChangeText } from "../plan_change_text.js";
import { historyHtml } from "../release_news.js";
import { listedAlerts } from "../screen_alerts.js";
import { sportLabel } from "../symbols.js";
import { missingText } from "../garmin_watch.js";

// Up to when everything was marked as read (set per render): what arrived later is new.
let seenAt = null;

const whenOf = (item) => item.at || item.since || null;
const momentOf = (item) => Date.parse(whenOf(item) || "");

/** Newest first; what has no moment keeps its order, after the rest. */
export function newestFirst(items) {
  return items
    .map((item, index) => ({ item, index, moment: momentOf(item) }))
    .sort((a, b) => {
      const x = Number.isNaN(a.moment), y = Number.isNaN(b.moment);
      if (x || y) return x === y ? a.index - b.index : x ? 1 : -1;
      return b.moment - a.moment || a.index - b.index;
    })
    .map(({ item }) => item);
}

// Your health, a connection that broke and another app that overwrites your plan come first.
const FIRST = new Set(["injury", "health", "login", "silent", "job", "plan_conflict"]);

export const urgentFirst = (items) => {
  const urgent = (n) => FIRST.has(n.alertKind || n.kind);
  return [...items.filter(urgent), ...items.filter((n) => !urgent(n))];
};

/** What you agreed to in a chat is no news; its undo stays in reach (#319). */
function agreedHtml(items) {
  if (!items?.length) return "";
  return `<details name="inbox-agreed" data-agreed><summary>${esc(t("Agreed in the chat"))} ${summarySpan(String(items.length))}</summary><ul class="inbox-list">${items.map(chatChangeHtml).join("")}</ul></details>`;
}

/** A quiet icon with a name for what you have not read yet, and the moment it arrived (#511).
 * A notice says itself whether it is unread; a proposal is new by its moment. */
export function stampHtml(item, seen = seenAt) {
  const moment = momentOf(item);
  const timed = !Number.isNaN(moment);
  const unread = item.unread ?? (timed && (!seen || moment > Date.parse(seen)));
  const icon = unread ? `<span class="inbox-new" role="img" aria-label="${esc(t("New"))}" title="${esc(t("New"))}">●</span>` : "";
  if (!timed) return icon;
  return `${icon}<time class="sub inbox-when" datetime="${esc(whenOf(item))}">${esc(dayDateTime(whenOf(item)))}</time>`;
}

// A plan change an AI app applied because you agreed in the chat (#319): what, which app,
// your words, and Undo while it can be undone.
function chatChangeHtml(item) {
  const name = item.author_name || t("an AI app");
  const undone = item.status === "undone";
  const undo = undone
    ? `<span class="sub">${esc(t("Undone."))}</span>`
    : item.undo_available
      ? `<button class="btn" type="button" data-chat-undo="${esc(String(item.id))}">${esc(t("Undo"))}</button>`
      : `<span class="sub">${esc(t(item.undo_why || ""))}</span>`;
  const why = item.by === "full_ai"
    ? t("Changed by {name} in full AI mode.", { name })
    : t("Agreed in the chat with {name}: “{words}”", { name, words: item.confirmation || "" });
  return `<li data-chat-change="${esc(String(item.id))}"><span class="chip planned">${esc(t("Training plan"))}</span>${stampHtml(item.unread === undefined ? { ...item, unread: false } : item)}
    <span>${esc(planChangeText(item.change))}</span>
    <p class="sub">${esc(why)} ${esc(item.why || "")}</p>
    <p class="actions">${undo} <span class="sub" data-chat-status role="status"></span></p></li>`;
}

// What comes after a plan without a race (#1226): the app's own proposal, from your test and
// what you did. You take it, change your answers first, or leave it.
function nextBlockHtml(item) {
  return `<li data-plan-proposal="${esc(String(item.id))}"><span class="chip planned">${esc(t("Training plan"))}</span>${stampHtml(item)}
    <span>${esc(planChangeText(item.change))}</span>
    <p class="sub">${esc(item.why || "")}</p>
    <p class="actions"><button class="btn primary" type="button" data-proposal-approve="${esc(String(item.id))}">${esc(t("Put it in my calendar"))}</button>
      <a class="btn" href="#/planning/builder?next=1">${esc(t("Change my answers first"))}</a>
      <button class="btn" type="button" data-proposal-reject="${esc(String(item.id))}">${esc(t("No, thank you"))}</button>
      <span class="sub" data-proposal-status role="status"></span></p></li>`;
}

function proposalHtml(item) {
  if (item.change?.action === "next_block") return nextBlockHtml(item);
  const who = item.role === "advisory"
    ? t("Proposed by {name}, advisory AI coach.", { name: item.author_name || t("an AI coach") })
    : t("Proposed by your AI coach.");
  const text = item.change?.text
    ? `<details name="inbox-proposals"><summary>${esc(t("What it would say"))} ${summarySpan(shortText(item.change.text))}</summary><p class="sub proposal-text">${esc(item.change.text)}</p></details>`
    : "";
  const adjust = item.change?.action === "adjust";
  const lines = adjust ? `<ul class="sub">${adjustLines(item.change).map((line) => `<li>${esc(line)}</li>`).join("")}</ul>` : "";
  return `<li data-plan-proposal="${esc(String(item.id))}"><span class="chip planned">${esc(t("Training plan"))}</span>${stampHtml(item)}
    <span>${esc(planChangeText(item.change))}</span>
    <p class="sub">${esc(who)} ${esc(item.why || "")}</p>${lines}${text}
    <p class="actions"><button class="btn primary" type="button" data-proposal-approve="${esc(String(item.id))}">${esc(adjust ? t("Carry out") : t("Approve and carry out"))}</button>
      <button class="btn" type="button" data-proposal-reject="${esc(String(item.id))}">${esc(adjust ? t("Do not do it") : t("Reject"))}</button>
      <span class="sub" data-proposal-status role="status"></span></p></li>`;
}

const LEVELS = { ok: N("go ahead"), ease: N("take it a bit easier"), flag: N("no hard training"), refuse: N("rest or very easy") };

function disagreementText(item) {
  const day = item.date ? longDate(item.date) : "";
  const level = (item.differences || []).find((d) => d.field === "safety_level");
  const name = item.author_name || t("an advisory AI coach");
  if (level) {
    return t("Second opinion for {day}: {name} says “{theirs}”, your AI coach “{mine}”.", { day, name, theirs: t(LEVELS[level.advisory] || level.advisory), mine: t(LEVELS[level.primary] || level.primary) });
  }
  return t("Second opinion for {day}: {name} decides differently on a session than your AI coach.", { day, name });
}

// A RunSynergy group training to adopt as the workout of its session, with its day (#113).
function groupHtml(item) {
  const name = [item.club, item.title].filter(Boolean).join(": ") || t("Group training");
  return `<li data-group-training="${esc(item.session_id)}"><span class="chip planned">RunSynergy</span>
    <span>${esc(t("{name} on {when}: adopt the workout from the group schedule for your Training geven session ({minutes} min).", { name, when: groupWhen(item), minutes: item.minutes }))}</span>
    ${groupMarksHtml(item)}
    <p class="actions"><button class="btn primary" type="button" data-adopt-group="${esc(item.session_id)}">${esc(t("Adopt"))}</button>
      <a href="${esc(item.link)}">${esc(t("Open your plan"))}</a>
      <span class="sub" role="status" data-group-status></span></p></li>`;
}

function decisionHtml(item) {
  if (item.kind === "plan_proposal") return proposalHtml(item);
  if (item.kind === "group_training") return groupHtml(item);
  return `<li><span class="chip planned">${esc(t("Thresholds"))}</span>${stampHtml(item)}
    <a href="${esc(item.link)}">${esc(t("New threshold for {sport}: {value}", { sport: sportLabel(item.sport).toLowerCase(), value: thresholdText(item) }))}</a></li>`;
}

function noticeText(item) {
  const day = item.date ? longDate(item.date) : "";
  switch (item.kind) {
    case "coach_missed":
      return t("Your AI coach skipped the {task} {n} times, last on {day}.", { task: t(item.task).toLowerCase(), n: item.count, day });
    case "horizon_missing":
      return missingText(item, day);
    case "horizon_duplicates":
      return t("Twice on your Garmin: {title} ({day}).", { title: item.title, day });
    case "horizon_outdated":
      return t("Old version on your Garmin: {title} ({day}).", { title: item.title, day });
    case "horizon_behind":
      if (item.resumes && item.through) return t("Nothing is planned between {start} and {day}. Ask your AI coach to fill the days between.", { start: longDate(item.through), day: longDate(item.resumes) });
      if (item.resumes) return t("Nothing is planned until {day}. Ask your AI coach to fill the days before it.", { day: longDate(item.resumes) });
      return t("Your plan runs only to {day}. Ask your AI coach to fill it up to {end}.", { day, end: item.end ? longDate(item.end) : "" });
    case "coach_disagreement":
      return disagreementText(item);
    case "screen_alert":
      return item.text;
    default:
      return item.kind;
  }
}

// Another app keeps overwriting the plan in a mirror (#110). The same words as the alert.
const MIRRORS = { intervals: N("intervals.icu"), garmin: N("Garmin"), calendar: N("your calendar") };
const SHOWN = 4;

function writerText(writer) {
  if (writer.startsWith("icu-app:")) return t("the app with number {id} in intervals.icu", { id: writer.slice(8) });
  if (writer.startsWith("icu-user:")) return t("the intervals.icu account {id}", { id: writer.slice(9) });
  return writer.replace(/^calendar-app:/, "");
}

export function conflictText(item) {
  const all = item.names || [];
  const shown = all.slice(0, SHOWN).join(", ");
  const names = all.length > SHOWN ? t("{names} and {n} more", { names: shown, n: all.length - SHOWN }) : shown;
  const parts = [t("Another app or device keeps changing your plan in {mirror} (since {since}): {names}.", { mirror: t(MIRRORS[item.mirror] || item.mirror), since: dayDateTime(item.since), names })];
  if (item.writer) parts.push(t("It was written by {writer}.", { writer: writerText(item.writer) }));
  if (item.mirror === "calendar") parts.push(t("VibeSynergy leaves calendar items as they are, so nothing was put back."));
  else if (item.held) parts.push(t("VibeSynergy put your plan back {n} times and has now stopped. Stop the other app first, then put your plan back here.", { n: item.count }));
  else parts.push(t("VibeSynergy put your plan back {n} times. Check which app writes there.", { n: item.count }));
  return parts.join(" ");
}

function conflictHtml(item) {
  const resume = item.held && item.mirror !== "calendar"
    ? `<p class="actions"><button class="btn primary" type="button" data-conflict-resume="${esc(item.mirror)}">${esc(t("The other app is stopped: put my plan back"))}</button>
      <span class="sub" data-conflict-status role="status"></span></p>`
    : "";
  return `<li data-plan-conflict="${esc(item.mirror)}"><span class="chip warning">${esc(t("Training plan"))}</span>${stampHtml(item)}
    <span>${esc(conflictText(item))}</span> <a href="${esc(item.link)}">${esc(t("Open your plan"))}</a>${resume}</li>`;
}

// A message from the group coach or the group in RunSynergy (#166): read only, private.
function messageHtml(n) {
  const head = t("{from} in {club}, {day}", { from: n.from || "RunSynergy", club: n.club || "RunSynergy", day: n.date ? longDate(n.date) : "" });
  return `<li data-runsynergy-message><span class="chip info">RunSynergy</span>${stampHtml(n)} <span>${esc(head)}</span>
    <p class="sub">${esc(n.text || "")}</p></li>`;
}

function noticeHtml(n) {
  if (n.kind === "model_fallback") {
    const line = n.count > 1 ? t("{n} times in two days.", { n: number(n.count) }) : "";
    const more = `<p><a href="${esc(n.link)}">${esc(t("Choose the models"))}</a></p>`;
    return `<li><span class="chip warning">${esc(t("Notice"))}</span>${stampHtml(n)} ${fallbackHtml(n, "inbox-fallbacks", { line, more })}</li>`;
  }
  if (n.kind === "runsynergy_message") return messageHtml(n);
  if (n.kind === "plan_conflict") return conflictHtml(n);
  if (n.kind === "plan_chat_change") return chatChangeHtml(n);
  return `<li${n.advice ? " data-advice-notice" : ""}><span class="chip ${n.advice ? "info" : "warning"}">${esc(n.advice ? t("Advice") : t("Notice"))}</span>${stampHtml(n)} <a href="${esc(n.link)}">${esc(noticeText(n))}</a></li>`;
}

// Any of these lines, with the key it is marked as read by.
const rowHtml = (n) => noticeHtml(n).replace("<li", `<li${n.unread ? ` data-unread="${esc(n.key)}"` : ""}`);

// The bell and the notices at the top follow what was read here.
const tellHeader = () => window.dispatchEvent(new Event("vibesynergy-alerts"));

// Following a notice, or opening its details, marks that one as read.
function bindReading(view) {
  view.querySelectorAll("[data-unread]").forEach((row) => {
    row.addEventListener("click", (event) => {
      if (!row.dataset.unread || !event.target.closest("a[href], summary")) return;
      const key = row.dataset.unread;
      delete row.dataset.unread;
      row.querySelector(".inbox-new")?.remove();
      post("inbox/seen", { key }).then(tellHeader, () => {});
    });
  });
}

// An alert that ended in the last week stays visible: what it was, when it started and when
// and how it ended (#224).
function resolvedHtml(item) {
  const how = item.by === "athlete" ? t("You resolved it") : t("It ended by itself");
  const started = item.since ? `${t("Started {when}", { when: dayDateTime(item.since) })} · ` : "";
  return `<li data-resolved-alert="${esc(item.key)}"><span class="chip info">${esc(t("Resolved"))}</span>
    <span>${esc(item.title)}</span>
    <span class="sub">${esc(item.text)} ${esc(started)}${esc(t("Ended {when}", { when: dayDateTime(item.ended) }))} · ${esc(how)}</span></li>`;
}

export async function render(view, { stale }) {
  document.title = `${t("Waiting for you")} · VibeSynergy`;
  const [{ data }, alerts] = await Promise.all([get("inbox"), get("alerts").catch(() => null)]);
  if (stale()) return;
  seenAt = data.seen_at || null;
  const decisions = newestFirst(data.decisions || []);
  const resolved = alerts?.data?.resolved || [];
  const notices = urgentFirst(newestFirst([...(data.notices || []), ...listedAlerts(alerts?.data, data)]));
  const unread = notices.filter((n) => n.unread);
  view.innerHTML = `<div class="page-head"><div><h1>${esc(t("Waiting for you"))}</h1>
      <p class="sub">${esc(t("Proposals only you can take or leave, then notices about what went wrong or needs attention. Each one opens where you handle it."))}</p></div></div>
    <section class="card" aria-labelledby="inbox-decisions"><h2 id="inbox-decisions">${esc(t("Your decision ({n})", { n: decisions.length }))}</h2>
      ${decisions.length ? `<ul class="inbox-list">${decisions.map(decisionHtml).join("")}</ul>` : `<p class="empty">${esc(t("Nothing waits for your decision."))}</p>`}</section>
    <section class="card" aria-labelledby="inbox-notices"><h2 id="inbox-notices">${esc(t("Notices ({n})", { n: notices.length }))}</h2>
      ${unread.length ? `<p class="actions"><button class="btn" type="button" data-all-read>${esc(t("Mark all as read"))}</button> <span class="sub" role="status" data-read-status></span></p>` : ""}
      ${notices.length ? `<ul class="inbox-list">${notices.map(rowHtml).join("")}</ul>` : `<p class="empty">${esc(t("All quiet."))}</p>`}
      ${agreedHtml(newestFirst(data.agreed || []))}
      ${historyHtml(data.releases)}</section>
    <section class="card" aria-labelledby="inbox-resolved" data-resolved-alerts><h2 id="inbox-resolved">${esc(t("Resolved in the last 7 days ({n})", { n: resolved.length }))}</h2>
      ${resolved.length ? `<ul class="inbox-list">${resolved.map(resolvedHtml).join("")}</ul>` : `<p class="empty">${esc(t("Nothing was resolved in the last 7 days."))}</p>`}</section>`;
  // A plan proposal is decided here: approving carries it out (#118).
  const decide = (button, decision) => {
    button.addEventListener("click", async () => {
      const row = button.closest("[data-plan-proposal]");
      const status = row.querySelector("[data-proposal-status]");
      row.querySelectorAll("button").forEach((b) => { b.disabled = true; });
      try {
        await post(`plan_proposals/${row.dataset.planProposal}/${decision}`, {});
        if (stale()) return;
        await render(view, { stale });
        tellHeader();
      } catch (error) {
        if (stale() || !row.isConnected) return;
        status.textContent = t(error.message);
        row.querySelectorAll("button").forEach((b) => { b.disabled = false; });
      }
    });
  };
  // Undo a change an AI app applied from the chat (#319).
  view.querySelectorAll("[data-chat-undo]").forEach((button) => {
    button.addEventListener("click", async () => {
      const row = button.closest("[data-chat-change]");
      const status = row.querySelector("[data-chat-status]");
      button.disabled = true;
      try {
        await post(`plan_chat_changes/${button.dataset.chatUndo}/undo`, {});
        if (stale()) return;
        await render(view, { stale });
        tellHeader();
      } catch (error) {
        if (stale() || !row.isConnected) return;
        status.textContent = t(error.message);
        button.disabled = false;
      }
    });
  });
  // A link from an AI app (#319) opens one proposal or change: show it first.
  const asked = new URLSearchParams(location.hash.split("?")[1] || "");
  const wanted = asked.get("proposal")
    ? view.querySelector(`[data-plan-proposal="${CSS.escape(asked.get("proposal"))}"]`)
    : asked.get("change")
      ? view.querySelector(`[data-chat-change="${CSS.escape(asked.get("change"))}"]`)
      : null;
  if (wanted) {
    const folded = wanted.closest("details");
    if (folded) folded.open = true;
    wanted.classList.add("inbox-target");
    wanted.setAttribute("tabindex", "-1");
    wanted.scrollIntoView({ block: "center" });
    wanted.focus({ preventScroll: true });
  }
  bindReading(view);
  view.querySelector("[data-all-read]")?.addEventListener("click", async (event) => {
    const button = event.currentTarget;
    button.disabled = true;
    try {
      // What has no moment is read by its key; the rest up to when this list was made.
      const keys = notices.filter((n) => Number.isNaN(momentOf(n))).map((n) => n.key);
      await post("inbox/seen", { until: data.now, keys });
      if (stale()) return;
      await render(view, { stale });
      if (stale()) return;
      tellHeader();
      const heading = view.querySelector("#inbox-notices");
      heading.setAttribute("tabindex", "-1");
      heading.focus();
    } catch (error) {
      if (stale() || !button.isConnected) return;
      view.querySelector("[data-read-status]").textContent = t(error.message);
      button.disabled = false;
    }
  });
  view.querySelectorAll("[data-proposal-approve]").forEach((b) => decide(b, "approve"));
  view.querySelectorAll("[data-proposal-reject]").forEach((b) => decide(b, "reject"));
  bindGroupTrainings(view);
  // The other app is stopped: the mirror puts the plan back again (#110).
  view.querySelectorAll("[data-conflict-resume]").forEach((button) => {
    button.addEventListener("click", async () => {
      const row = button.closest("[data-plan-conflict]");
      const status = row.querySelector("[data-conflict-status]");
      button.disabled = true;
      try {
        await post(`plan_conflict/${button.dataset.conflictResume}/resume`, {});
        if (stale()) return;
        await render(view, { stale });
        tellHeader();
      } catch (error) {
        if (stale() || !row.isConnected) return;
        status.textContent = t(error.message);
        button.disabled = false;
      }
    });
  });
}
