// A change to the plan in one line, for Waiting for you and the Coach page.
import { longDate } from "./format.js";
import { t } from "./i18n.js";
import { sportLabel } from "./symbols.js";

const sport = (change) => (change.sport ? ` (${sportLabel(change.sport)})` : "");

const ADJUST = {
  added: (v) => t("Add {name} on {day}.", v),
  changed: (v) => t("Change {name} on {day}.", v),
  moved: (v) => t("Move {name} from {from} to {day}.", v),
  removed: (v) => t("Drop {name} on {day}.", v),
};

/** What a proposed adjustment would change, line by line. */
export function adjustLines(change) {
  const items = (change?.items || []).map((i) =>
    ADJUST[i.what]({ name: i.name || t("a session"), day: longDate(i.date), from: i.from ? longDate(i.from) : "" }));
  const weeks = (change?.weeks || []).map((monday) =>
    t("Change the note, hours or targets of the week of {day}.", { day: longDate(monday) }));
  return [...items, ...weeks];
}

/** What an AI coach proposes to change in the plan (#118), in one line. */
export function planChangeText(change) {
  const c = change || {};
  const day = c.date ? longDate(c.date) : "";
  const name = `${c.name || t("a session")}${sport(c)}`;
  switch (c.action) {
    case "add":
      return t("Add {name} on {day}.", { name, day });
    case "change":
      return c.from_date && c.from_date !== c.date
        ? t("Change {name} and move it from {from} to {day}.", { name, from: longDate(c.from_date), day })
        : t("Change {name} on {day}.", { name, day });
    case "move":
      return t("Move {name} from {from} to {day}.", { name, from: c.from_date ? longDate(c.from_date) : "", day });
    case "skip":
      return t("Drop {name} on {day}.", { name, day });
    // Put a skipped session back as it was (#330).
    case "put_back":
      return t("Put {name} back on {day}.", { name, day });
    case "week":
      return c.phase || c.kind || c.hours || c.targets
        ? t("Change plan week {week}.", { week: c.week })
        : t("New note for plan week {week}.", { week: c.week });
    // Undo a whole plan revision (#229).
    case "revision_revert":
      return t("Undo plan revision {n}.", { n: c.revision });
    // The plan builder run again from a day on (#643): a whole-season rebuild.
    case "replan":
      return c.release_agreed
        ? t("Rebuild your plan from {day} on, the weeks you agreed to included.", { day })
        : t("Rebuild your plan from {day} on.", { day });
    // One proposal after a complaint, missed weeks or poor recovery.
    case "adjust":
      return t("Adjust your plan: {cause}.", { cause: c.cause || "" });
    case "target":
      return t("New weekly target for plan week {week}{sport}.", { week: c.week, sport: sport(c) });
    // What comes after a plan without a race (#1226).
    case "next_block":
      return c.race
        ? t("Go on toward {name} on {date}, from {first}.", { name: c.name, date: longDate(c.date), first: longDate(c.first) })
        : t("Your next block: {name}, from {first} until {date}.", { name: c.name, date: longDate(c.date), first: longDate(c.first) });
    // Races and events (#91).
    case "race_add":
      return t("Add the race {name} on {day}.", { name: c.name || "", day });
    case "race_change":
      return t("Change the race {name} on {day}.", { name: c.name || "", day });
    case "race_delete":
      return t("Delete the race {name} on {day}.", { name: c.name || "", day });
    case "event_add":
      return t("Add {name} to your events on {day}.", { name: c.name || "", day });
    case "event_change":
      return t("Change the event {name} on {day}.", { name: c.name || "", day });
    case "event_delete":
      return t("Delete the event {name} on {day}.", { name: c.name || "", day });
    case "race_revert":
    case "event_revert":
      return t("Undo the last change to {name}.", { name: c.name || "" });
    // The athlete's limits (#332): a limit changes the plan, so an AI coach proposes it.
    case "limit_add":
      return t("Add the limit “{text}”: {what}.", { text: c.text || "", what: c.understood || "" });
    case "limit_change":
      return t("Change the limit to “{text}”: {what}.", { text: c.text || "", what: c.understood || "" });
    case "limit_reading":
      return t("Read the limit “{text}” as: {what}.", { text: c.text || "", what: c.understood || "" });
    case "limit_end":
      return t("End the limit “{text}”.", { text: c.text || "" });
    default:
      return t("A change to your plan.");
  }
}
