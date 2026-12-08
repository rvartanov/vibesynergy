// Plan → Season (#229 phase 4, #247): every week of your season plan up to your
// A race (or the last race when that is later): the phase, the kind of week, the hours per
// sport, the races and events on it, this week marked, and the weeks beyond the plan
// horizon marked "planned, can still change". Below: the latest plan revisions, each with
// its cause, what it says (a large change beyond the horizon, a setting that did not fit),
// the per-week before and after, and the shared actions of change_entry.js: undo the whole
// revision ("Herstellen") or comment on it ("Commentaar geven"), with your AI coach's answers.
import { summarySpan } from "./accordion.js";
import { get } from "./api.js";
import { holdsInput } from "./dirty_forms.js";
import { esc, hoursMinutes, isNum, longDate, shortDate, shortDay, userDate, userDateTime } from "./format.js";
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
const TENTATIVE = N("planned, can still change");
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

// The first week beyond the horizon carries the mark; the weeks after it say it to a screen
// reader only, so the table does not repeat it on every row.
function weekRowHtml(week, index, weeks) {
  const name = weekName(week);
  const firstBeyond = week.horizon === "beyond" && weeks[index - 1]?.horizon !== "beyond";
  let tentative = "";
  if (firstBeyond) tentative = `<span class="chip">${esc(t(TENTATIVE))}</span>`;
  else if (week.horizon === "beyond") tentative = `<span class="visually-hidden">${esc(t(TENTATIVE))}</span>`;
  const marks = [week.current ? `<span class="chip planned">${esc(t("this week"))}</span>` : "", tentative].join(" ").trim();
  const hours = hoursText(week.hours) || plannedText(week.planned);
  const happenings = [
    ...week.races.map((r) => `<li><span class="chip race">${esc(raceText(r))}</span></li>`),
    ...week.events.map((e) => `<li>${esc(eventText(e))}</li>`),
  ].join("");
  return `<tr${week.current ? ' aria-current="true" class="season-now"' : ""}${week.horizon === "beyond" ? ' data-tentative' : ""}>
    <th scope="row">${esc(name)}<div class="sub">${esc(shortDate(week.monday))}</div>${marks ? `<div>${marks}</div>` : ""}</th>
    <td>${esc(week.phase || "–")}</td>
    <td>${esc(week.kind ? t(KINDS[week.kind] || week.kind) : "–")}</td>
    <td>${esc(hours || "–")}</td>
    <td>${happenings ? `<ul class="plain">${happenings}</ul>` : ""}</td>
  </tr>`;
}

function weeksHtml(data) {
  if (!data.weeks.length) {
    return `<section class="card"><h2>${esc(t("Weeks"))}</h2><p class="sub">${esc(t("Your season plan has no weeks ahead yet. Your AI coach builds them with the plan builder."))}</p></section>`;
  }
  const until = data.goal || data.last_race;
  const intro = until
    ? t("Up to {race} on {date}.", { race: until.name, date: longDate(until.date) })
    : "";
  return `<section class="card" aria-labelledby="season-weeks-title">
    <h2 id="season-weeks-title">${esc(t("Weeks"))}</h2>
    <p class="sub">${esc(intro)} ${esc(t("Up to {date} your AI coach adapts the sessions day by day; after that they are planned, but can still change.", { date: userDate(data.horizon_end) }))}</p>
    <div class="table-wrap"><table class="season-weeks">
      <caption class="visually-hidden">${esc(t("Your season, week by week"))}</caption>
      <thead><tr><th scope="col">${esc(t("Week"))}</th><th scope="col">${esc(t("Phase"))}</th><th scope="col">${esc(t("Kind"))}</th><th scope="col">${esc(t("Hours per sport"))}</th><th scope="col">${esc(t("Races and events"))}</th></tr></thead>
      <tbody>${data.weeks.map((week, i, all) => weekRowHtml(week, i, all)).join("")}</tbody>
    </table></div>
  </section>`;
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

function revisionsHtml(data, { canAct, focus }) {
  const list = data.revisions || [];
  return `<section aria-labelledby="season-revisions-title">
    <h2 id="season-revisions-title">${esc(t("Latest plan revisions"))}</h2>
    ${list.length
      ? list.map((change, i) => {
        const mine = String(change.id) === focus;
        // The revision a link names, or else the newest, opens with its weeks.
        return revisionHtml(change, { canAct, focus: mine, open: mine || (!focus && i === 0) });
      }).join("")
      : `<p class="sub">${esc(t("No plan revision yet."))}</p>`}
  </section>`;
}

// Your open drafts (#245): changes of the builder settings or a race or event that change
// nothing until you carry them out. A settings draft is edited on Build a plan; a race or
// event draft opens in the race card on this page (`editRaceDraft`).
function draftsSectionHtml(drafts, { raceEdits }) {
  if (!drafts.length) return "";
  const editHref = (d) => (d.kind === "settings" ? "#/planning/builder" : raceEdits ? null : "#/planning/season");
  return `<section class="card" aria-labelledby="season-drafts-title" data-season-drafts>
    <h2 id="season-drafts-title" tabindex="-1">${esc(t("Drafts"))}</h2>
    ${draftsHtml(drafts, { heading: false, editHref, all: true })}
    <p class="sub" role="status" aria-live="polite" data-drafts-status></p>
  </section>`;
}

/**
 * Draw the season view: the weeks into `weeksRoot` (else into `root`), the drafts and the
 * latest revisions into `root`. `focus` is a revision id from the address; `editRaceDraft`
 * opens a race or event draft in the race card; `changed()` runs after a draft was carried
 * out or discarded (the races may have changed). Returns `{ redraw, focusRevision }`;
 * `focusRevision()` scrolls to and focuses the revision `focus` names, once the page is
 * complete.
 */
export async function mountSeason(root, { weeksRoot = null, stale, readOnly = false, focus = "", editRaceDraft = null, changed = () => {} } = {}) {
  let drafts = [];
  // `weeksOnly`: leave the drafts and revisions as they are (a comment is being written).
  const draw = async ({ weeksOnly = false } = {}) => {
    const [reply, found] = await Promise.all([
      get("plan/season", focus ? { revision: focus } : {}),
      readOnly ? [] : loadDrafts(),
    ]);
    if (stale()) return;
    const data = reply.data;
    drafts = found;
    const rest = `${draftsSectionHtml(drafts, { raceEdits: Boolean(editRaceDraft) })}${revisionsHtml(data, { canAct: !readOnly, focus })}`;
    if (weeksRoot) {
      weeksRoot.innerHTML = weeksHtml(data);
      if (weeksOnly) return;
      root.innerHTML = rest;
    } else root.innerHTML = `${weeksHtml(data)}${rest}`;
    bindChangeEntries(root, draw);
  };
  if (!readOnly) {
    bindDrafts(root, {
      drafts: () => drafts,
      onEdit: editRaceDraft,
      after: async (text, focusOn) => {
        await draw();
        if (stale()) return;
        await changed();
        if (stale()) return;
        const line = root.querySelector("[data-drafts-status]");
        if (line) {
          line.textContent = text;
          (focusOn?.isConnected ? focusOn : root.querySelector("#season-drafts-title"))?.focus();
        } else {
          // No draft left: the status goes with the newest revision, which now has the focus.
          const status = document.querySelector("#route-status");
          if (status) status.textContent = text;
          root.querySelector("#season-revisions-title")?.setAttribute("tabindex", "-1");
          root.querySelector("#season-revisions-title")?.focus();
        }
      },
    });
  }
  await draw();
  const focusRevision = () => {
    if (stale() || !focus) return;
    const target = root.querySelector(`#season-revision-${CSS.escape(focus)}`);
    // Someone who is already working in the season view keeps the focus where it is.
    const busy = root.contains(document.activeElement) && document.activeElement !== target;
    if (target && !busy) {
      target.scrollIntoView({ block: "start" });
      target.focus();
    }
  };
  // Another card changed the plan: draw again, but never over a comment being written.
  const redraw = () => draw({ weeksOnly: holdsInput(root) });
  return { redraw, focusRevision };
}
