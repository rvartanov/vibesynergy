// Coach and plan text as a short, ordered card (#501). One shared renderer for every place
// the AI coach's words show. The coach writes a small markdown subset: `#` title, a lead
// line, `##` section heads (Totals, Per day, Watch out, Next), `###` a day block, `-` bullets
// (two spaces deeper = the detail of a line), `**bold**` and a leading `!` for a warning
// line. Plain tokens get the app's own marks: sport names the sport icon, Z1…Z7 the zone
// badge, weekdays a small day chip, durations a tabular figure.
//
// Escape first: the text is untrusted. Every piece of text goes through esc() before it is
// part of the markup; the only markup is what this file builds. Text without any structure
// (old prose) renders as paragraphs, so nothing the coach wrote disappears.
import { esc } from "./format.js";
import { t } from "./i18n.js";
import { sportIcon, sportLabel } from "./symbols.js";
import { calIcon } from "./calendar_icons.js";
import { zoneBadge } from "./zone_presentation.js";

// The words that are a sport, in English and Dutch → the sport key of ds_icons.js.
const SPORT_WORDS = {
  swim: "swim", swimming: "swim", zwemmen: "swim", zwem: "swim",
  bike: "bike", biking: "bike", cycling: "bike", fietsen: "bike", fiets: "bike",
  run: "run", running: "run", hardlopen: "run",
  strength: "strength", kracht: "strength", krachttraining: "strength",
  mobility: "mobility", mobiliteit: "mobility",
  walk: "walk", walking: "walk", wandelen: "walk",
};
const WEEKDAYS = new Set([
  "mon", "tue", "wed", "thu", "fri", "sat", "sun",
  "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
]);
// Dutch weekdays are only a day chip as a heading ("Do" and "Zo" are also plain words).
const HEADING_DAYS = new Set([
  ...WEEKDAYS, "ma", "di", "wo", "do", "vr", "za", "zo",
  "maandag", "dinsdag", "woensdag", "donderdag", "vrijdag", "zaterdag", "zondag",
]);
// Section heads that hold warnings: every line in them gets the warning icon.
const WATCH_HEADS = new Set(["watch out", "let op"]);

const TOKEN = new RegExp([
  String.raw`(?<zone>\bZ[1-7]\b)`,
  String.raw`(?<sport>\b(?:${Object.keys(SPORT_WORDS).join("|")})\b)`,
  String.raw`(?<day>\b(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\b)`,
  String.raw`(?<dur>(?<![\w.,])\d+(?:h\d{0,2}|')(?!\w)|(?<![\w.,])\d+ ?min\b)`,
].join("|"), "gi");

function tokens(text) {
  let out = "";
  let last = 0;
  for (const m of text.matchAll(TOKEN)) {
    out += esc(text.slice(last, m.index));
    last = m.index + m[0].length;
    const g = m.groups;
    if (g.zone) out += zoneBadge(Number(g.zone.slice(1)));
    else if (g.sport) {
      const key = SPORT_WORDS[g.sport.toLowerCase()];
      out += `<span class="rt-sport" data-sport="${key}"><span class="sport-icon">${sportIcon(key)}</span>${esc(g.sport)}</span>`;
    } else if (g.day) {
      // "sat" and "wed" are words too: only the capitalised abbreviation is a day.
      out += /^[A-Z]/.test(g.day) ? `<span class="rt-day">${esc(g.day)}</span>` : esc(g.day);
    }
    else out += `<span class="rt-dur">${esc(g.dur)}</span>`;
  }
  return out + esc(text.slice(last));
}

/** One line of text as markup: **bold** first, then the tokens inside and between. */
export function inlineHtml(text) {
  return String(text ?? "").split(/(\*\*[^*\n]+\*\*)/).map((part) => {
    const bold = /^\*\*([^*\n]+)\*\*$/.exec(part);
    return bold ? `<strong>${tokens(bold[1])}</strong>` : tokens(part);
  }).join("");
}

const warnIcon = () => calIcon("behind", t("Watch out"), { cls: "rt-warn-icon cal-status is-behind", size: 16 });

// Parse ------------------------------------------------------------------------------------

/** The text as blocks: { title, lead, loose, sections }. A section is { head, level, items }
 * with level 2 (`##`) or 3 (`###`, a day); an item is { text, depth, warn }. */
export function parseRich(text) {
  const lines = String(text ?? "").replaceAll("\r", "").split("\n");
  const doc = { title: "", lead: [], sections: [], structured: false };
  let current = null;
  let paragraph = null;
  const flush = () => {
    if (paragraph) (current ? current.items : doc.lead).push({ text: paragraph.join("\n"), depth: 0, para: true });
    paragraph = null;
  };
  for (const raw of lines) {
    const line = raw.replace(/\s+$/, "");
    const head = /^(#{1,3})\s+(.+)$/.exec(line.trim());
    if (!line.trim()) { flush(); continue; }
    if (head) {
      flush();
      doc.structured = true;
      const level = head[1].length;
      if (level === 1 && !doc.title && !doc.sections.length && !doc.lead.length) doc.title = head[2].trim();
      else {
        current = { head: head[2].trim(), level: level === 3 ? 3 : 2, items: [] };
        doc.sections.push(current);
      }
      continue;
    }
    const bullet = /^(\s*)[-*•]\s+(.*)$/.exec(line);
    if (bullet) {
      flush();
      doc.structured = true;
      let body = bullet[2].trim();
      const warn = /^!\s*/.test(body);
      if (warn) body = body.replace(/^!\s*/, "");
      const depth = Math.min(2, Math.floor(bullet[1].replaceAll("\t", "  ").length / 2));
      (current ? current.items : doc.lead).push({ text: body, depth, warn, bullet: true });
      continue;
    }
    if (/^!\s*\S/.test(line.trim())) {
      flush();
      doc.structured = true;
      (current ? current.items : doc.lead).push({ text: line.trim().replace(/^!\s*/, ""), depth: 0, warn: true, bullet: true });
      continue;
    }
    (paragraph ||= []).push(line.trim());
  }
  flush();
  return doc;
}

// Render ------------------------------------------------------------------------------------

const para = (item) => `<p class="rt-p">${item.text.split("\n").map(inlineHtml).join("<br>")}</p>`;

function lineHtml(item, watch) {
  const warn = item.warn || watch;
  const mark = warn ? `${warnIcon()} ` : "";
  return `<li class="rt-line${warn ? " is-warn" : ""}" data-depth="${item.depth}">${mark}${inlineHtml(item.text)}</li>`;
}

function itemsHtml(items, watch) {
  return items.map((i) => (i.bullet ? lineHtml(i, watch) : `<li class="rt-line rt-line-p" data-depth="0">${inlineHtml(i.text.replaceAll("\n", " "))}</li>`)).join("");
}

function sectionHtml(sec, level) {
  const key = sec.head.trim().toLowerCase();
  const watch = WATCH_HEADS.has(key);
  const day = sec.level === 3 && HEADING_DAYS.has(key.split(/\s+/)[0]);
  let heading;
  if (day) {
    const [first, ...rest] = sec.head.trim().split(/\s+/);
    heading = `<span class="rt-day">${esc(first)}</span>${rest.length ? ` ${inlineHtml(rest.join(" "))}` : ""}`;
  } else heading = inlineHtml(sec.head);
  const tag = Math.min(6, level + (sec.level === 3 ? 2 : 1));
  const list = sec.items.length ? `<ul class="rt-lines">${itemsHtml(sec.items, watch)}</ul>` : "";
  return `<section class="rt-block rt-section${sec.level === 3 ? " rt-daily" : ""}${watch ? " rt-watch" : ""}"><h${tag} class="rt-head">${heading}</h${tag}>${list}</section>`;
}

/** The text above the first heading in the order it was written (#965): a list stays below the
 * sentence it belongs to. */
function leadHtml(items) {
  let out = "";
  for (let i = 0; i < items.length;) {
    if (!items[i].bullet) { out += para(items[i++]); continue; }
    const from = i;
    while (i < items.length && items[i].bullet) i += 1;
    out += `<ul class="rt-lines">${itemsHtml(items.slice(from, i), false)}</ul>`;
  }
  return out;
}

let more = 0;

/** The coach's text as markup. `level` is the heading level of the title (sections go below
 * it). `collapse` puts the sections after the first into one closed "More" row; a "Watch out"
 * block always stays in view. Without structure the text is paragraphs. */
export function richTextHtml(text, { level = 3, collapse = true } = {}) {
  const doc = parseRich(text);
  if (!String(text ?? "").trim()) return "";
  if (!doc.structured) {
    const paras = String(text).replaceAll("\r", "").trim().split(/\n\s*\n/);
    return `<div class="rich-text rt-plain">${paras.map((p) => para({ text: p.trim() })).join("")}</div>`;
  }
  const lead = doc.lead.length ? `<div class="rt-block rt-lead">${leadHtml(doc.lead)}</div>` : "";
  const title = doc.title ? `<div class="rt-block rt-title"><h${level}>${inlineHtml(doc.title)}</h${level}></div>` : "";
  const isWatch = (s) => WATCH_HEADS.has(s.head.trim().toLowerCase());
  // A day block belongs to the section above it ("Per day"): it is as visible as that one.
  const groups = [];
  for (const sec of doc.sections) {
    if (sec.level === 3 && groups.length) groups.at(-1).push(sec);
    else groups.push([sec]);
  }
  const watch = groups.filter((g) => isWatch(g[0]));
  const rest = groups.filter((g) => !isWatch(g[0]));
  const render = (g) => g.map((s) => sectionHtml(s, level)).join("");
  const first = rest.length && !collapse ? rest : rest.slice(0, 1);
  const tail = collapse ? rest.slice(1) : [];
  more += 1;
  const hidden = tail.length
    ? `<details class="collapsible rt-more" name="rt-more-${more}"><summary>${esc(t("More"))}</summary>${tail.map(render).join("")}</details>`
    : "";
  return `<div class="rich-text">${title}${lead}${first.map(render).join("")}${watch.map(render).join("")}${hidden}</div>`;
}

/** The text in a few plain words for a closed row: its title, else its first sentence line. */
export function richSummary(text) {
  const doc = parseRich(text);
  const first = doc.title || doc.lead.find((i) => !i.bullet)?.text || doc.lead[0]?.text || doc.sections[0]?.head || "";
  return first.replaceAll("**", "").split("\n")[0].trim();
}

/** True when the text uses the card notation (a title, a head, a bullet or a `!` line). */
export const isStructured = (text) => parseRich(text).structured;

/** A coach text where the page used to show one escaped paragraph: the ordered card when
 * the text has structure, else exactly the paragraph it was (`cls` and `attrs` stay on it). */
export function coachTextHtml(text, { cls = "", attrs = "", level = 4, card = cls } = {}) {
  const value = String(text ?? "");
  const a = attrs ? ` ${attrs}` : "";
  if (!isStructured(value)) return `<p${cls ? ` class="${esc(cls)}"` : ""}${a}>${esc(value)}</p>`;
  return `<div${card ? ` class="${esc(card)}"` : ""}${a}>${richTextHtml(value, { level })}</div>`;
}
