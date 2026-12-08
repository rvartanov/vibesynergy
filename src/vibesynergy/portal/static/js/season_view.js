// The season plan's weeks in one line (Calendar → Overview, #247), and the plan's open drafts
// and latest revisions at the bottom of Build a plan (#229 phase 4, #247; the former
// Plan → Season page). Each revision has its cause, what it says (a large change beyond the
// horizon, a setting that did not fit), the per-week before and after, and the shared
// actions of change_entry.js: undo the whole revision ("Herstellen") or comment on it
// ("Commentaar geven"), with your AI coach's answers.
import { summarySpan } from "./accordion.js";
import { get } from "./api.js";
import { esc, hoursMinutes, isNum, shortDate, shortDay, userDateTime } from "./format.js";
import { N, t } from "./i18n.js";
import { sportLabel } from "./symbols.js";
import { bindChangeEntries, changeEntryHtml } from "./change_entry.js";
import { bindDrafts, draftsHtml, loadDrafts } from "./plan_preview.js";

const KINDS = {
  load: N("Load week"),
  recovery: N("Recovery week"),
  race: N("Race week"),
  taper: N("Taper week"),
};
const PRIORITY = { A: N("A race"), B: N("B race"), C: N("C race") };
const EVENT_KINDS = {
  camp: N("Training camp"),
  tocht: N("Challenge"),
  group_training: N("Group training"),
  coaching_session: N("Coaching a session"),
  unavailable: N("Not available"),
  other: N("Other event"),
};
const FLAGS = {
  large_beyond_horizon: N("Large change beyond the horizon."),
  no_clear_cause: N("No clear cause."),
  interrupted: N("Interrupted: a newer change went first, so your AI coach did not finish fine-tuning it."),
};

function hoursText(hours) {
  const parts = Object.entries(hours || {})
    .filter(([, h]) => isNum(h) && h > 0)
    .map(([sport, h]) => `${sportLabel(sport)} ${hoursMinutes(h * 3600)}`);
  return parts.join(" · ");
}

function plannedText(planned) {
  const parts = Object.entries(planned || {})
    .filter(([, p]) => p.seconds > 0)
    .map(([sport, p]) => `${sportLabel(sport)} ${hoursMinutes(p.seconds)}`);
  return parts.join(" · ");
}

function raceText(race) {
  const what = race.priority ? `${t(PRIORITY[race.priority])}: ` : "";
  return `${what}${race.name} (${shortDay(race.date)})`;
}

function eventText(event) {
  const kind = EVENT_KINDS[event.kind] ? `${t(EVENT_KINDS[event.kind])}: ` : "";
  const when = event.end_date && event.end_date !== event.date ? `${shortDay(event.date)} – ${shortDay(event.end_date)}` : shortDay(event.date);
  return `${kind}${event.name} (${when})`;
}

// A week's name: its number in the plan, else the date of its Monday.
export function weekName(week) {
  return week.n != null ? t("Week {n}", { n: week.n }) : t("Week of {date}", { date: shortDate(week.monday) });
}

// A week of the season in one line, as its row in the table says it: phase, kind, hours per
// sport, races and events. Calendar → Overview shows it on a closed week (#247). Empty when
// the plan says nothing about the week.
export function weekLine(week) {
  return [
    week.phase,
    week.kind ? t(KINDS[week.kind] || week.kind) : "",
    hoursText(week.hours) || plannedText(week.planned),
    ...(week.races || []).map(raceText),
    ...(week.events || []).map(eventText),
  ].filter(Boolean).join(" · ");
}

function stateText(state) {
  if (!state) return t("none");
  const bits = [state.phase, state.kind ? t(KINDS[state.kind] || state.kind) : "", hoursText(state.hours) || state.hours_label].filter(Boolean);
  return bits.join(" · ") || t("none");
}

function targetText(target) {
  const value = target.after?.time_s ?? null;
  const before = target.before?.time_s ?? null;
  const fmt = (s) => (isNum(s) ? hoursMinutes(s) : t("none"));
  return t("{sport} target: {before} → {after}", { sport: sportLabel(target.sport), before: fmt(before), after: fmt(value) });
}

function sessionLines(week) {
  const lines = [];
  for (const s of week.added) lines.push(t("Added: {name}, {date}", { name: s.name || "", date: shortDay(s.date) }));
  for (const s of week.changed) lines.push(t("Changed: {name}, {date}", { name: s.name || "", date: shortDay(s.date) }));
  for (const s of week.moved) lines.push(t("Moved: {name}, {from} to {date}", { name: s.name || "", from: shortDay(s.from), date: shortDay(s.date) }));
  for (const s of week.removed) lines.push(t("Taken out: {name}, {date}", { name: s.name || "", date: shortDay(s.date) }));
  return lines;
}

function diffHtml(weeks) {
  if (!weeks?.length) return `<p class="sub">${esc(t("No week changed."))}</p>`;
  const rows = weeks.map((w) => {
    const name = w.week != null ? t("Week {n}", { n: w.week }) : t("Week of {date}", { date: shortDate(w.monday) });
    const week = w.before || w.after
      ? `<p>${esc(t("Before"))}: ${esc(stateText(w.before))}<br>${esc(t("After"))}: ${esc(stateText(w.after))}</p>`
      : "";
    const more = [...(w.targets || []).map(targetText), ...sessionLines(w)];
    return `<li><b>${esc(name)}</b> <span class="sub">${esc(shortDate(w.monday))}</span>${week}${more.length ? `<ul>${more.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}</li>`;
  }).join("");
  return `<ul class="plain season-diff">${rows}</ul>`;
}

function flagLines(cause) {
  const out = [];
  for (const flag of cause?.flags || []) {
    if (FLAGS[flag.kind]) out.push(t(FLAGS[flag.kind]));
    else if (["setting", "mobility", "core", "recent", "kb_rule_missing", "preferences", "preference"].includes(flag.kind) && flag.text) out.push(flag.text);
  }
  return out;
}

function revisionHtml(change, { canAct, focus, open }) {
  const author = change.author === "portal" || change.author === "athlete" ? t("You") : t("AI coach");
  const flags = flagLines(change.cause);
  const status = change.status === "reverted" ? ` <span class="chip">${esc(t("Undone"))}</span>` : "";
  return `<article class="card season-revision" id="season-revision-${esc(String(change.id))}"${focus ? ' tabindex="-1"' : ""} aria-labelledby="season-revision-title-${esc(String(change.id))}">
    <h3 id="season-revision-title-${esc(String(change.id))}">${esc(t("Plan revision {n}", { n: change.id }))}${status}</h3>
    <p class="sub">${esc(userDateTime(change.at))} · ${esc(author)}</p>
    <p>${esc(change.title)}</p>
    ${flags.length ? `<ul class="season-flags">${flags.map((f) => `<li>${esc(f)}</li>`).join("")}</ul>` : ""}
    <details class="collapsible" name="season-revisions"${open ? " open" : ""}><summary>${esc(t("What changed, per week"))} ${summarySpan(t("{n} weeks", { n: (change.diff?.weeks || []).length }))}</summary>${diffHtml(change.diff?.weeks)}</details>
    ${changeEntryHtml(change, { canAct, body: false, link: false })}
  </article>`;
}

// The latest revisions: one closed row at the bottom of Build a plan, with a one-line summary
// (the newest revision), open when an address names a revision.
function revisionsHtml(data, { canAct, focus, open }) {
  const list = data.revisions || [];
  const newest = list[0];
  const line = newest ? `${t("Plan revision {n}", { n: newest.id })} · ${userDateTime(newest.at)}` : t("No plan revision yet.");
  return `<details class="collapsible card" name="builder-more" data-plan-revisions${open ? " open" : ""}>
    <summary><h2 id="season-revisions-title">${esc(t("Latest plan revisions"))}</h2> ${summarySpan(line)}</summary>
    ${list.length
      ? list.map((change, i) => {
        const mine = String(change.id) === focus;
        // The revision a link names, or else the newest, opens with its weeks.
        return revisionHtml(change, { canAct, focus: mine, open: mine || (!focus && i === 0) });
      }).join("")
      : `<p class="sub">${esc(t("No plan revision yet."))}</p>`}
  </details>`;
}

// Your open drafts (#245): changes of the plan settings or a race or event that change
// nothing until you carry them out. A settings draft is the form on this page; a race or
// event draft is edited on Plan → Events.
function draftsSectionHtml(drafts) {
  if (!drafts.length) return "";
  const editHref = (d) => (d.kind === "settings" ? "#/planning/builder" : "#/planning/events");
  return `<section class="card" aria-labelledby="season-drafts-title" data-season-drafts>
    <h2 id="season-drafts-title" tabindex="-1">${esc(t("Drafts"))}</h2>
    ${draftsHtml(drafts, { heading: false, editHref, all: true })}
    <p class="sub" role="status" aria-live="polite" data-drafts-status></p>
  </section>`;
}

/**
 * Draw the open drafts and the latest revisions into `root` (Build a plan, #247). `focus` is
 * a revision id from the address: its row opens. Returns `{ focusRevision }`;
 * `focusRevision()` scrolls to and focuses the revision `focus` names, once the page is
 * complete.
 */
export async function mountPlanChanges(root, { stale, readOnly = false, focus = "" } = {}) {
  let drafts = [];
  const draw = async () => {
    const [reply, found] = await Promise.all([
      get("plan/season", focus ? { revision: focus } : {}),
      readOnly ? [] : loadDrafts(),
    ]);
    if (stale()) return;
    drafts = found;
    // A redraw keeps the revisions row as it was; the first draw opens it for a named one.
    const was = root.querySelector("[data-plan-revisions]");
    const open = was ? was.open : Boolean(focus);
    root.innerHTML = `${draftsSectionHtml(drafts)}${revisionsHtml(reply.data, { canAct: !readOnly, focus, open })}`;
    bindChangeEntries(root, draw);
  };
  if (!readOnly) {
    bindDrafts(root, {
      drafts: () => drafts,
      after: async (text, focusOn) => {
        await draw();
        if (stale()) return;
        const line = root.querySelector("[data-drafts-status]");
        if (line) {
          line.textContent = text;
          (focusOn?.isConnected ? focusOn : root.querySelector("#season-drafts-title"))?.focus();
        } else {
          // No draft left: the status goes with the revisions, which now have the focus.
          const status = document.querySelector("#route-status");
          if (status) status.textContent = text;
          root.querySelector("[data-plan-revisions] > summary")?.focus();
        }
      },
    });
  }
  await draw();
  const focusRevision = () => {
    if (stale() || !focus) return;
    const target = root.querySelector(`#season-revision-${CSS.escape(focus)}`);
    // Someone who is already working on the page (in the form or here) keeps the focus.
    const now = document.activeElement;
    const busy = now !== target && (root.contains(now) || Boolean(now?.matches?.("input, textarea, select, [contenteditable]")));
    if (target && !busy) {
      target.scrollIntoView({ block: "start" });
      target.focus();
    }
  };
  return { focusRevision };
}
