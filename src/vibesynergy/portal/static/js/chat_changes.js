// What the AI coach changed in one answer (#423): one compact, collapsed line ("5 changes
// made") under the answer; opened, one entry per thing that changed, in plain words, with its
// own Undo and Comment. The server groups the answer's writes and describes them
// (query/chat_changes.py: kind, action, name, date, fields from → to), so the main chat, the
// overlay and the extra conversations show the same thing. A change that waits for the
// athlete is never folded away: it stays above the line. Everything is set as text.
import { clockOfText, hoursMinutes, km, number, userDate, weight } from "./format.js";
import { N, t } from "./i18n.js";
import { purposeLabel } from "./purpose_mark.js";
import { amount, NAMES as PLACES, placeName } from "./size_names.js";

// One label per kind (a race and an event count together); the count is shown next to it.
const KINDS = {
  race: N("races and events"),
  event: N("races and events"),
  session: N("sessions"),
  week: N("plan weeks"),
  memory: N("memory"),
  note: N("diary notes"),
  injury: N("complaints"),
  knowledge: N("knowledge base"),
  zones: N("zones and thresholds"),
  activity: N("activities"),
  measurement: N("measurements"),
  limit: N("limits"),
  settings: N("plan settings"),
  plan: N("changes to the season plan"),
  comment: N("comments"),
  log: N("coach log"),
  checkin: N("check-ins"),
  night: N("sleep measurements"),
  route: N("routes"),
  other: N("other changes"),
};
const ACTIONS = {
  add: N("Added"),
  change: N("Changed"),
  remove: N("Removed"),
  skip: N("Skipped"),
  put_back: N("Put back"),
  move: N("Moved"),
  end: N("Ended"),
  publish: N("Published"),
  revert: N("Put back"),
};
const FIELDS = {
  name: N("name"),
  date: N("date"),
  end_date: N("last day"),
  priority: N("priority"),
  start_time: N("start time"),
  sport: N("sport"),
  location: N("place"),
  goal_time: N("goal time"),
  distance_m: N("distance"),
  kind: N("type"),
  purpose: N("purpose"),
  rpe: N("effort (RPE)"),
  feel: N("feel"),
  insight: N("public insight"),
  text: N("text"),
  tags: N("Tags"),
  sleep_quality: N("Sleep quality"),
  soreness: N("muscle soreness"),
  mood: N("Mood"),
  stress: N("Stress"),
  motivation: N("Motivation"),
  note: N("note"),
  weight_kg: N("Weight"),
  blood_pressure: N("Blood pressure"),
  pulse: N("Pulse"),
  minutes: N("Duration"),
};
/** A change typed in by hand, undone like the + button's; the others are plan changes. */
export const isTyped = (id) => String(id).startsWith("manual-");
const DAY = /^\d{4}-\d{2}-\d{2}$/;

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function value(field, raw) {
  if (raw === null || raw === undefined || raw === "") return "–";
  if (field === "distance_m") return km(raw);
  if (field === "start_time") return clockOfText(raw);
  if (field === "weight_kg") return weight(raw);
  if (field === "blood_pressure") return `${raw} mmHg`;
  if (field === "pulse") return `${number(Number(raw))} bpm`;
  if (field === "minutes") return hoursMinutes(Number(raw) * 60);
  if (PLACES[field]) return amount(field, raw);
  if (field === "purpose") return raw === "auto" ? t("Automatic") : t(purposeLabel(raw));
  if (field === "insight") return t("being written again");
  return DAY.test(String(raw)) ? userDate(raw) : String(raw);
}

/** The thing a change was made to, in words: "Spring 10k, 05-04-2030", "“Prefers Thursdays”". */
export function subject(entry) {
  const day = entry.date ? userDate(entry.date) : "";
  const range = day && entry.end_date && entry.end_date !== entry.date ? `${day} – ${userDate(entry.end_date)}` : day;
  const named = [entry.name, range].filter(Boolean).join(", ");
  if (entry.label && !named) return t(entry.label); // done through the app's own door (chat_app.py)
  switch (entry.kind) {
    case "week":
      return entry.number ? t("Week {n}", { n: entry.number }) : t("A plan week");
    case "memory":
    case "note":
      return [entry.text ? `“${entry.text}”` : "", entry.kind === "note" ? range : ""].filter(Boolean).join(", ") || t("A note");
    case "comment":
      return entry.text ? `“${entry.text}”` : t("A comment");
    case "log":
      return t("An entry in the coach log");
    case "limit":
      return entry.text ? `“${entry.text}”` : t("A limit");
    case "settings":
      return t("The plan settings");
    case "plan":
      return t("The season plan");
    case "checkin":
      return [t("Check-in"), range].filter(Boolean).join(", ");
    case "measurement":
      return [t("Measurement"), range].filter(Boolean).join(", ");
    case "night":
      return [t("Sleep measurement"), range].filter(Boolean).join(", ");
    case "zones":
      return t("Zones and thresholds");
    case "injury":
      return entry.name || t("A complaint");
    case "knowledge":
      return entry.name || t("A text in the knowledge base");
    case "activity":
      return named || t("An activity");
    case "route":
      return named ? t("Route: {name}", { name: named }) : t("A route");
    default:
      return named || t("A change");
  }
}

/** The fields that changed, "date: 05-03-2030 → 06-03-2030", for what is short enough. */
export function fieldLines(entry) {
  return (entry.fields || []).map((f) => {
    const label = PLACES[f.field] ? placeName(f.field) : t(FIELDS[f.field] || f.field);
    // What it was is not always known (a purpose, an effort): then only the new value.
    return "from" in f ? `${label}: ${value(f.field, f.from)} → ${value(f.field, f.to)}` : `${label}: ${value(f.field, f.to)}`;
  });
}

/** "5 changes made", with a count per kind when there is more than one kind. */
export function summaryText(changes) {
  const total = changes.total;
  const head = total === 1 ? t("1 change made") : t("{n} changes made", { n: total });
  const labels = new Map();
  for (const [kind, count] of Object.entries(changes.counts || {})) {
    const label = t(KINDS[kind] || KINDS.other);
    labels.set(label, (labels.get(label) || 0) + count);
  }
  if (labels.size < 2) return head;
  return `${head} (${[...labels].map(([label, count]) => `${label}: ${count}`).join(", ")})`;
}

function entryNode(entry) {
  const li = el("li", "chat-change");
  if (entry.action === "move" || (entry.fields || []).some((f) => f.field === "date" && entry.kind === "session")) entry.action ||= "move";
  const line = el("p", "chat-change-what");
  line.append(el("strong", null, `${t(ACTIONS[entry.action] || ACTIONS.change)}: `), document.createTextNode(subject(entry)));
  li.append(line);
  const fields = fieldLines(entry);
  if (fields.length) {
    const list = el("ul", "chat-change-fields sub");
    for (const text of fields) list.append(el("li", null, text));
    li.append(list);
  }
  const actions = el("div", "chat-change-actions");
  if (entry.undone) {
    actions.append(el("span", "chip", t("Undone")));
  } else if (entry.undo?.changes?.length) {
    const button = el("button", "btn small", t("Undo"));
    button.type = "button";
    button.dataset.chatUndo = entry.undo.changes.join(",");
    actions.append(button);
    if (entry.link) actions.append(link(entry.link, entry.undo.changes.every(isTyped) ? t("Show") : t("Comment")));
  } else if (entry.link) {
    actions.append(link(entry.link, entry.page_undo ? t("Undo or comment") : t("Show")));
  }
  if (actions.childNodes.length) li.append(actions);
  return li;
}

function link(href, words) {
  const a = el("a", null, words);
  a.href = href;
  return a;
}

function waitingNode(item) {
  const li = el("li", "chat-change chat-waiting");
  const what = item.what ? subject(item.what) : "";
  li.append(el("span", null, what ? `${what} ` : ""));
  if (item.queued) li.append(el("span", "chip", t("Follows by itself after the running change")));
  else if (item.link) li.append(link(item.link, t("Waiting for you")));
  else li.append(el("span", "chip", t("Waiting for you")));
  return li;
}

/**
 * The changes of one answer (``message.changes``): the waiting ones as a plain list, then the
 * collapsed summary. Null when the answer changed nothing and nothing waits.
 */
export function changesNode(changes) {
  if (!changes || (!changes.total && !changes.waiting?.length)) return null;
  const wrap = el("div", "chat-changes");
  if (changes.waiting?.length) {
    const list = el("ul", "chat-tools chat-waiting-list");
    for (const item of changes.waiting) list.append(waitingNode(item));
    wrap.append(list);
  }
  if (changes.total) {
    // One open at a time: the group name closes the others (rule 5).
    const fold = el("details", "chat-changes-fold");
    fold.setAttribute("name", "chat-changes");
    fold.append(el("summary", null, summaryText(changes)));
    const list = el("ul", "chat-change-list");
    for (const entry of changes.entries) list.append(entryNode(entry));
    fold.append(list);
    if (changes.undo_all?.length) {
      const all = el("button", "btn small", t("Undo everything from this answer"));
      all.type = "button";
      all.dataset.chatUndoAll = changes.undo_all.join(",");
      fold.append(all);
    }
    wrap.append(fold);
  }
  return wrap;
}
