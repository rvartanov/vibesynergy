// Repeating events and the workout that goes with an event (#424), for the races and events
// form (race_events.js). Like an item in a phone calendar: the form starts with name, kind,
// date, time and duration; "Repeat" is one closed row whose summary says the pattern
// ("Every Tuesday") and that opens the pattern and its end only when asked for. A date of a
// repeating event is changed or deleted from that date, and Save or Delete then asks, like a
// phone calendar, "This event only" or "All future events". A save sends the repeat only
// when you changed the Repeat row. The rule has the server's shape (query/race_series.py): byday as
// MO … SU, interval in weeks, until a date or none.
import { summarySpan } from "./accordion.js";
import { chipValues, chipsHtml } from "./chips.js";
import { esc, shortDay, userDate, weekdayName } from "./format.js";
import { N, t } from "./i18n.js";

export const CODES = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"];
const EVERY = [1, 2, 3, 4];
export const SESSION_SPORT_LABELS = {
  run: N("Running"),
  trail: N("Trail running"),
  ride: N("Cycling"),
  swim: N("Swimming"),
  strength: N("Strength"),
  triathlon: N("Triathlon"),
  duathlon: N("Duathlon"),
  other: N("Other sport"),
};

const weekdayOf = (iso) => (new Date(`${iso}T00:00:00Z`).getUTCDay() + 6) % 7;

/** The pattern in words: "Every Tuesday", "Every 2 weeks on Tue, Thu", "… until 30-06-2027";
 * "Does not repeat" without a rule. */
export function repeatText(rule) {
  if (!rule || !rule.byday?.length) return t("Does not repeat");
  const days = rule.byday.map((c) => CODES.indexOf(c)).filter((i) => i >= 0);
  const every = Number(rule.interval || 1);
  let text;
  if (every === 1 && days.length === 1) text = t("Every {day}", { day: weekdayName(days[0], { long: true }) });
  else {
    const names = days.map((i) => weekdayName(i)).join(", ");
    text = every === 1 ? t("Every week on {days}", { days: names }) : t("Every {n} weeks on {days}", { n: every, days: names });
  }
  return rule.until ? `${text} ${t("until {date}", { date: userDate(rule.until) })}` : text;
}

/** The closed "Repeat" row and, inside it, the pattern: how often, which days and the end. */
export function repeatHtml(rule, day) {
  const on = Boolean(rule?.byday?.length);
  const every = Number(rule?.interval || 1);
  const choices = [...new Set([...EVERY, every])].sort((a, b) => a - b);
  const options = [`<option value=""${on ? "" : " selected"}>${esc(t("Does not repeat"))}</option>`, ...choices.map((n) => `<option value="${n}"${on && n === every ? " selected" : ""}>${esc(n === 1 ? t("Every week") : t("Every {n} weeks", { n }))}</option>`)].join("");
  const picked = on ? rule.byday.map((c) => String(CODES.indexOf(c))) : day ? [String(weekdayOf(day))] : [];
  const until = rule?.until || "";
  return `<details class="collapsible event-more" name="race-form-more" data-repeat-box>
      <summary>${esc(t("Repeat"))} ${summarySpan(repeatText(on ? rule : null), "data-repeat-summary")}</summary>
      <div class="field"><label for="race-repeat_every">${esc(t("How often"))}</label><select id="race-repeat_every" name="repeat_every" autocomplete="off">${options}</select></div>
      <div data-repeat-more${on ? "" : " hidden"}>
        ${chipsHtml("repeat_days", picked, { legend: t("On which days"), none: null, min: 1 })}
        <fieldset class="field event-ends"><legend>${esc(t("Ends"))}</legend>
          <label><input type="radio" name="repeat_ends" value="never"${until ? "" : " checked"}> ${esc(t("Never"))}</label>
          <label><input type="radio" name="repeat_ends" value="on"${until ? " checked" : ""}> ${esc(t("On a date"))}</label>
          <div class="field" data-repeat-until${until ? "" : " hidden"}><label for="race-repeat_until">${esc(t("Last date"))}</label><input id="race-repeat_until" name="repeat_until" type="date" value="${esc(until)}"></div>
        </fieldset>
      </div>
    </details>`;
}

/** The rule as the form holds it now; {} when it does not repeat (that clears a stored one). */
export function readRepeat(form) {
  const every = form.elements.repeat_every?.value || "";
  if (!every) return {};
  const days = chipValues(form, "repeat_days").map((i) => CODES[Number(i)]);
  const ends = form.querySelector('input[name="repeat_ends"]:checked')?.value;
  const until = ends === "on" ? form.elements.repeat_until.value || null : null;
  return { freq: "WEEKLY", interval: Number(every), byday: days, until };
}

/** Show what fits the choice: the days and end only when it repeats, the last date only for
 * "On a date"; the summary follows. Run after every change in the Repeat row. */
export function syncRepeat(form) {
  const box = form.querySelector("[data-repeat-box]");
  if (!box) return;
  const day = form.elements.date?.value;
  if (!form.elements.repeat_every.value && day) {
    // Not repeating yet: the days start at the date's own weekday.
    const own = String(weekdayOf(day));
    for (const chip of box.querySelectorAll("[data-chip-value]")) chip.setAttribute("aria-pressed", String(chip.dataset.chipValue === own));
  }
  const rule = readRepeat(form);
  box.querySelector("[data-repeat-more]").hidden = !rule.byday;
  box.querySelector("[data-repeat-until]").hidden = form.querySelector('input[name="repeat_ends"]:checked')?.value !== "on";
  box.querySelector("[data-repeat-summary]").textContent = repeatText(rule.byday ? rule : null);
  const last = form.querySelector("[data-end-date]");
  if (last) last.hidden = Boolean(rule.byday); // a repeating event lasts one day
}

/** The workout's state in words: "Running · 60 min · not made yet". */
export function sessionText(session) {
  if (!session) return t("None");
  const parts = [t(SESSION_SPORT_LABELS[session.sport] || session.sport), t("{n} min", { n: session.duration_min })];
  if (session.state === "empty") parts.push(t("not made yet"));
  else if (session.state === "filled") parts.push(t("made"));
  return parts.join(" · ");
}

/** The closed "Workout" row: whether you train during it, its sport and minutes. */
export function sessionHtml(session, sports) {
  const on = Boolean(session);
  const sportOptions = sports.map((s) => `<option value="${esc(s)}"${s === (session?.sport || "run") ? " selected" : ""}>${esc(t(SESSION_SPORT_LABELS[s] || s))}</option>`).join("");
  return `<details class="collapsible event-more" name="race-form-more" data-session-box>
      <summary>${esc(t("Workout"))} ${summarySpan(sessionText(session), "data-session-summary")}</summary>
      <p class="sub" id="race-session-hint">${esc(t("It starts empty: only its sport and minutes. Nothing goes to your watch until the workout is made."))}</p>
      <div class="field field-check"><label><input type="checkbox" name="session_on" aria-describedby="race-session-hint"${on ? " checked" : ""}> ${esc(t("I train during it"))}</label></div>
      <div class="race-form-grid" data-session-more${on ? "" : " hidden"}>
        <div class="field"><label for="race-session_sport">${esc(t("Sport"))}</label><select id="race-session_sport" name="session_sport">${sportOptions}</select></div>
        <div class="field"><label for="race-session_minutes">${esc(t("Minutes"))}</label><input id="race-session_minutes" name="session_minutes" type="number" inputmode="numeric" min="5" max="1440" step="5" value="${esc(String(session?.duration_min ?? 60))}"></div>
      </div>
    </details>`;
}

export function readSession(form) {
  if (!form.elements.session_on?.checked) return {};
  return { sport: form.elements.session_sport.value, duration_min: form.elements.session_minutes.value };
}

export function syncSession(form) {
  const box = form.querySelector("[data-session-box]");
  if (!box) return;
  const on = form.elements.session_on.checked;
  box.querySelector("[data-session-more]").hidden = !on;
  const value = readSession(form);
  box.querySelector("[data-session-summary]").textContent = sessionText(on ? { ...value, duration_min: Number(value.duration_min) || 0 } : null);
}

/** The question after Save or Delete on one date of a repeating event, as a phone calendar
 * asks it: this event only, or this one and all future ones. Hidden until asked. */
export function scopeAskHtml() {
  return `<div class="notice" data-scope-ask role="group" aria-labelledby="race-scope-text" hidden>
      <p id="race-scope-text" data-scope-text></p>
      <p class="actions"><button class="btn primary" type="button" data-scope-pick="one">${esc(t("This event only"))}</button>
      <button class="btn" type="button" data-scope-pick="following">${esc(t("All future events"))}</button>
      <button class="btn" type="button" data-scope-pick="">${esc(t("Cancel"))}</button></p></div>`;
}

/** Ask which dates a save (`deleting` false) or a delete of one date is for; focus goes to
 * the first answer. The answer arrives as a click on a [data-scope-pick] button. */
export function askScope(form, deleting) {
  const box = form.querySelector("[data-scope-ask]");
  if (!box) return;
  form.dataset.scopeFor = deleting ? "delete" : "save";
  box.querySelector("[data-scope-text]").textContent = deleting
    ? t("This event repeats. Delete only this date, or this date and all future ones?")
    : t("This event repeats. Save the change for this date only, or for this date and all future ones?");
  box.hidden = false;
  box.querySelector("[data-scope-pick]").focus();
}

/** Mark the Repeat row as changed by you: only then does a save send the repeat (#424), so
 * saving an edit never changes the repeat by itself. */
export function touchRepeat(form) {
  if (form) form.dataset.repeatTouched = "1";
}

/** The words for the AI coach to make the workout of an event on its date (not sent). */
export function askCoachText(item) {
  const s = item.session || {};
  return t("Make the workout for {name} on {date}: {sport}, {minutes} minutes.", {
    name: item.name,
    date: shortDay(item.date),
    sport: t(SESSION_SPORT_LABELS[s.sport] || s.sport || ""),
    minutes: s.duration_min ?? "",
  });
}

// After saving one of these kinds, a quiet line offers to let the AI coach fit the weeks
// around it (the owner's rule of 07-12-2026); saving itself never changes the plan.
// A race too (#424 part 2): saving it no longer rebuilds the plan; the AI coach revises the
// taper before it and the recovery after it (``weeks``, from the KB) when you ask.
export const ADJUST_KINDS = ["race", "camp", "tocht", "group_training", "unavailable"];
const ADJUST_DATES = 4; // the dates of a repeating event the request names

/** The ISO week number of a date (2027-01-05 → 1). */
export function isoWeek(iso) {
  const day = new Date(`${iso}T00:00:00Z`);
  const thursday = new Date(day);
  thursday.setUTCDate(day.getUTCDate() + 3 - ((day.getUTCDay() + 6) % 7));
  const first = new Date(Date.UTC(thursday.getUTCFullYear(), 0, 4));
  return 1 + Math.round(((thursday - first) / 86400000 - 3 + ((first.getUTCDay() + 6) % 7)) / 7);
}

// The dates an event covers, as words, and its first and last day: one date, a span, or
// the next dates of a repeating event.
function eventSpan(item) {
  if (item.kind === "race" && item.weeks?.first && item.weeks?.last) {
    return { first: item.weeks.first, last: item.weeks.last, words: shortDay(item.date) };
  }
  const occurrence = /@\d{4}-\d{2}-\d{2}$/.test(item.id || "");
  if (item.repeat && !occurrence && item.occurrences?.length) {
    const next = item.occurrences.filter((o) => o.date >= (item.next || o.date)).slice(0, ADJUST_DATES);
    const days = next.length ? next.map((o) => o.date) : [item.date];
    return { first: days[0], last: days[days.length - 1], words: days.map(shortDay).join(", ") };
  }
  const last = item.end_date && item.end_date > item.date ? item.end_date : item.date;
  const words = last === item.date ? shortDay(item.date) : `${shortDay(item.date)} – ${shortDay(last)}`;
  return { first: item.date, last, words };
}

function weeksOf(span) {
  const from = isoWeek(span.first);
  const to = isoWeek(span.last);
  return from === to ? String(from) : `${from}–${to}`;
}

/** The quiet line after saving: "Your plan for week 3–4 can absorb this better." */
export function adjustLine(item) {
  return t("Your plan for week {weeks} can absorb this better.", { weeks: weeksOf(eventSpan(item)) });
}

/** The request the AI coach gets, written out in the chat and not sent: the event, its
 * dates and the weeks, revised only there through a plan concept. */
export function adjustText(item, kindLabel) {
  const span = eventSpan(item);
  if (item.kind === "race") {
    return t("Race \"{name}\" on {date}, priority {priority}. Please revise only week {weeks} of my plan for it: the taper before it and the recovery after it, as the method gives them, through a plan concept with a preview.", {
      name: item.name,
      date: span.words,
      priority: item.priority || t("not set"),
      weeks: weeksOf(span),
    });
  }
  return t("{kind} \"{name}\" on {dates}. Please revise only week {weeks} of my plan for it, through a plan concept with a preview, and spread the load as evenly as possible within the method's rules.", {
    kind: kindLabel,
    name: item.name,
    dates: span.words,
    weeks: weeksOf(span),
  });
}
