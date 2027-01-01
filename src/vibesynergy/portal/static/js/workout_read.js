// A workout in plain words (docs/FEATURES.md, "Reading a workout"): what to do, how it should
// feel from 1 to 10, and your own heart rate, pace or power beside it. A bar shows the blocks
// to scale. The feel per zone comes from the knowledge base and the numbers from your confirmed
// thresholds (`meta`, query/workout_reading.py); without thresholds only the feel shows. A
// workout with a line this does not know is not read: the caller then shows the text itself.
import { clock, distanceUnit, esc, isNum, km, metresPerUnit, number } from "./format.js";
import { language, t } from "./i18n.js";
import { sportFamily } from "./sport_units.js";

let reading = null;
export function setReading(value) {
  reading = value?.feel ? value : null;
}

const SECTIONS = {
  warmup: "warmup", "warm up": "warmup", "main set": "work", main: "work", cooldown: "cooldown", "cool down": "cooldown",
};
const KINDS = { warmup: "warmup", cooldown: "cooldown", rest: "rest", recovery: "recovery", interval: "work", active: "work" };
const REPEAT = /^([A-Za-z][A-Za-z ]*?)?\s*(\d+)x$/;
const TIME = /^(?=\d)(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?$/;
const LENGTH = /^(\d+(?:[.,]\d+)?)(mtr|km)$/;
const PCT = /^(\d+)(?:-(\d+))?%$/;
const ZONE = /^Z(\d)(?:-Z(\d))?$/;
const RPE = /\bRPE\s*(\d+(?:[.,]\d+)?)(?:\s?[-–]\s?(\d+(?:[.,]\d+)?))?(?:\s?\/\s?10)?/i;
const decimal = (text) => Number(text.replace(",", "."));
const RPM = /^(\d+)(?:-(\d+))?rpm$/;

// One "- …" line as data; null when it is not a step (as workout_model.parse_step).
function parseStep(text, section) {
  let tokens = text.trim().split(/\s+/);
  const step = { kind: section || "work", cue: "" };
  const lap = tokens.findIndex((x, i) => x.toLowerCase() === "press" && tokens[i + 1]?.toLowerCase() === "lap");
  if (lap >= 0) {
    step.lap = true;
    tokens = tokens.toSpliced ? tokens.toSpliced(lap, 2) : tokens.filter((_, i) => i !== lap && i !== lap + 1);
  }
  const at = tokens.findIndex((x) => TIME.test(x) || LENGTH.test(x));
  if (at < 0) return null;
  step.cue = tokens.slice(0, at).join(" ");
  const time = TIME.exec(tokens[at]);
  if (time) step.seconds = Number(time[1] || 0) * 3600 + Number(time[2] || 0) * 60 + Number(time[3] || 0);
  else {
    const [, n, unit] = LENGTH.exec(tokens[at]);
    step.metres = Number(n.replace(",", ".")) * (unit === "km" ? 1000 : 1);
  }
  const rest = tokens.slice(at + 1);
  for (let i = 0; i < rest.length; i += 1) {
    const token = rest[i];
    let m;
    if (token.startsWith("intensity=")) {
      step.kind = KINDS[token.slice(10).toLowerCase()];
      if (!step.kind) return null;
    } else if (token === "free") step.target = null;
    else if (token === "rest") step.kind = "rest";
    else if ((m = PCT.exec(token))) {
      const next = rest[i + 1];
      const type = next?.toUpperCase() === "LTHR" ? "pct_lthr" : next === "Pace" ? "pct_pace" : "pct_ftp";
      if (type !== "pct_ftp") i += 1;
      step.target = { type, low: Number(m[1]), high: Number(m[2] || m[1]) };
    } else if ((m = ZONE.exec(token)) && ["HR", "Pace"].includes(rest[i + 1])) {
      i += 1;
      step.target = { type: rest[i] === "HR" ? "hr" : "pace", low: Number(m[1]), high: Number(m[2] || m[1]) };
    } else if ((m = RPM.exec(token))) step.cadence = [Number(m[1]), Number(m[2] || m[1])];
    else return null;
  }
  return step;
}

/** The workout as `{ intro, parts }`, a part being a step or `{ times, steps }`; null when a
 * line is not known or there is no step. */
export function readWorkout(description) {
  const intro = [];
  const parts = [];
  let section = null;
  let repeat = null;
  for (const raw of String(description || "").replaceAll("\r", "").split("\n")) {
    const line = raw.trim();
    if (!line) {
      repeat = null;
      continue;
    }
    if (line.toLowerCase() === "[garmin]") return null; // exercises, not steps
    if (/^-\s/.test(line)) {
      const step = parseStep(line.slice(1), section);
      if (!step) return null;
      (repeat ? repeat.steps : parts).push(step);
      continue;
    }
    const head = SECTIONS[line.toLowerCase()];
    const times = REPEAT.exec(line);
    if (head) {
      section = head;
      repeat = null;
    } else if (times && (!times[1] || SECTIONS[times[1].trim().toLowerCase()])) {
      if (times[1]) section = SECTIONS[times[1].trim().toLowerCase()];
      repeat = { times: Number(times[2]), steps: [] };
      parts.push(repeat);
    } else if (!parts.length && !section && !times) intro.push(line);
    else return null;
  }
  const kept = together(parts.filter((p) => !p.steps || p.steps.length));
  const steps = kept.flatMap((p) => p.steps || [p]);
  if (!steps.length) return null;
  // "Moderate = RPE 5-6" in the text above says how a step with that word should feel.
  const legend = new Map([...intro.join(" ").matchAll(/([\p{L}]+) = RPE (\d+)(?:-(\d+))?/gu)]
    .map((m) => [m[1].toLowerCase(), [Number(m[2]), Number(m[3] || m[2])]]));
  for (const step of steps) {
    const own = RPE.exec(step.cue);
    if (own) {
      step.effort = [decimal(own[1]), decimal(own[2] || own[1])];
      step.cue = step.cue.replace(RPE, "").replace(/[\s,]*\)/, ")").replace(/\(\s*\)/, "").replace(/\s+/g, " ").replace(/[\s,]+$/, "").trim();
    } else if (/\bCSS\b/.test(step.cue)) {
      // The cue names the pace itself, closer than the zone the step carries for the watch.
      step.target = null;
    } else step.effort = legend.get(step.cue.split(/\s+/)[0].toLowerCase()) || null;
  }
  return { intro, parts: kept };
}

// The same step and rest written out several times read as one line with "2 times".
function together(parts) {
  const out = [];
  const same = (a, b) => a && b && !a.steps && !b.steps && JSON.stringify(a) === JSON.stringify(b);
  for (let i = 0; i < parts.length;) {
    const [a, b] = [parts[i], parts[i + 1]];
    let times = 1;
    if (b && !a.steps && !b.steps && (b.kind === "rest" || b.kind === "recovery")) {
      while (same(a, parts[i + 2 * times]) && same(b, parts[i + 2 * times + 1])) times += 1;
    }
    out.push(times > 1 ? { times, steps: [a, b] } : a);
    i += times > 1 ? 2 * times : 1;
  }
  return out;
}

// Walking has no words or paces of its own: the zones are those of running.
const sportOf = (sport) => /walk|hik/i.test(sport || "") ? "" : ({ run: "run", cycle: "bike", pool_swim: "swim", open_water_swim: "swim" })[sportFamily(sport)] || "";

// The zone a step's target lies in: a zone as it stands, a percentage by its middle.
function zoneOf(step, sport) {
  const target = step.target;
  if (!target) return null;
  if (target.type === "hr" || target.type === "pace") return Math.round((target.low + target.high) / 2);
  const tables = reading.upper_pct?.[target.type] || {};
  const edges = tables[sport] || Object.values(tables)[0];
  if (!edges) return null;
  const middle = (target.low + target.high) / 2;
  const at = edges.findIndex((top) => middle <= top);
  return at < 0 ? edges.length + 1 : at + 1;
}

const inLanguage = (texts) => texts?.[language()] || texts?.en || [];
const span = (low, high) => (low === high ? low : t("{low} to {high}", { low, high }));

function rangeText(low, high, words) {
  if (low == null && high == null) return "";
  if (low == null) return words.under(high);
  if (high == null) return words.over(low);
  return words.between(span(low, high));
}

const BEATS = {
  under: (n) => t("under {n} beats a minute", { n: n + 1 }),
  over: (n) => t("over {n} beats a minute", { n: n - 1 }),
  between: (text) => t("{range} beats a minute", { range: text }),
};
const WATTS = {
  under: (n) => t("under {n} watts", { n: n + 1 }),
  over: (n) => t("over {n} watts", { n: n - 1 }),
  between: (text) => t("{range} watts", { range: text }),
};

function heartRate(own, target, zone) {
  if (target?.type === "pct_lthr" && own.lthr) return rangeText(Math.round((target.low / 100) * own.lthr), Math.round((target.high / 100) * own.lthr), BEATS);
  const zones = own.zones?.hr;
  const [low, high] = target?.type === "hr" ? [target.low, target.high] : [zone, zone];
  if (!zones?.[low - 1] || !zones[high - 1] || zones[low - 1].empty) return "";
  return rangeText(zones[low - 1].low, zones[high - 1].high, BEATS);
}

function power(own, target, zone) {
  if (target?.type === "pct_ftp" && own.power) return rangeText(Math.round((target.low / 100) * own.power), Math.round((target.high / 100) * own.power), WATTS);
  const found = own.zones?.power?.[zone - 1];
  return found ? rangeText(found.low || null, found.high, WATTS) : "";
}

// Seconds per km or per 100 m, the slow edge first; shown per mile where that is the unit.
function pace(own, target, zone, sport) {
  let slow;
  let fast;
  if (target?.type === "pct_pace" && own.pace) {
    slow = own.pace / (target.low / 100);
    fast = own.pace / (target.high / 100);
  } else {
    const zones = own.zones?.pace;
    const [low, high] = target?.type === "pace" ? [target.low, target.high] : [zone, zone];
    if (!zones?.[low - 1] || !zones[high - 1]) return "";
    slow = zones[low - 1].slow;
    fast = zones[high - 1].fast;
  }
  const swim = sport === "swim";
  const shown = (s) => clock(swim ? s : (s * metresPerUnit()) / 1000);
  const unit = swim ? t("per 100 m") : t("per {unit}", { unit: distanceUnit() });
  if (slow == null && fast == null) return "";
  if (slow == null) return t("slower than {pace} {unit}", { pace: shown(fast), unit });
  if (fast == null) return t("faster than {pace} {unit}", { pace: shown(slow), unit });
  return `${span(shown(fast), shown(slow))} ${unit}`;
}

// A ride's power as heart rate, with the method's own points: the two zone models differ.
function rideHeart(target) {
  const rule = reading.ride_power;
  if (target.type !== "pct_ftp" || !rule || target.high > rule.above) return null;
  const heart = (ftp) => {
    const points = rule.heart_rate;
    const x = Math.min(Math.max(ftp, points[0][0]), points.at(-1)[0]);
    const i = points.findIndex(([top], n) => n && x <= top);
    const [[x0, y0], [x1, y1]] = [points[i - 1], points[i]];
    return Math.round(y0 + ((y1 - y0) * (x - x0)) / (x1 - x0));
  };
  const low = target.low === target.high ? target.low - rule.band : target.low;
  return { type: "pct_lthr", low: heart(low), high: heart(target.high) };
}

// The step's own measure first; a longer step of work names the zone's others too.
function measures(step, zone, sport) {
  const own = reading.own?.[sport];
  if (!own || !step.target) return [];
  const main = { pct_lthr: "hr", hr: "hr", pct_ftp: "power", pct_pace: "pace", pace: "pace" }[step.target.type];
  const read = {
    hr: (target) => heartRate(own, target, zone),
    power: (target) => power(own, target, zone),
    pace: (target) => pace(own, target, zone, sport),
  };
  // A target over several zones, or an effort of its own, has no other range beside it.
  const wide = ["hr", "pace"].includes(step.target.type) && step.target.low !== step.target.high;
  const more = !wide && !step.effort && ["work", "recovery"].includes(step.kind) && !restful(step, sport) && step.seconds >= reading.feel.other_from_s
    ? { run: ["hr", "pace"].filter((kind) => kind !== main).map((kind) => read[kind](null)), bike: [rideHeart(step.target)].map((target) => target && read.hr(target)) }[sport] || []
    : [];
  return [read[main](step.target), ...more].filter(Boolean);
}

export function lengthText(step) {
  if (isNum(step.metres)) return step.metres >= 1000 ? km(step.metres) : t("{n} m", { n: number(step.metres) });
  const s = step.seconds;
  if (s < 60 || (s % 60 && s < 120)) return t("{n} s", { n: s });
  if (s >= 3600) {
    const minutes = Math.round(s / 60);
    return minutes % 60 ? t("{h} h {m} min", { h: Math.floor(minutes / 60), m: minutes % 60 }) : t("{n} h", { n: minutes / 60 });
  }
  return s % 60 ? t("{m} min {s} s", { m: Math.floor(s / 60), s: s % 60 }) : t("{n} min", { n: s / 60 });
}

// How hard as a zone from 1 to 7: from the effort the step names itself, else from its target.
function levelOf(step, sport) {
  if (!step.effort) return zoneOf(step, sport);
  const middle = (step.effort[0] + step.effort[1]) / 2;
  return Math.max(0, reading.feel.effort.findLastIndex((n) => n <= middle)) + 1;
}

// Rest between the work: standing still, or a recovery that is not itself worth a zone.
const restful = (step, sport) => step.kind === "rest" || (step.kind === "recovery" && (levelOf(step, sport) || 0) <= 2);

const EASY = /^(easy|light|relaxed|licht|rustig|los)( (run|running|lopen))?$/i;
// A walk is not an easy run: then the cue says what to do.
const WALKING = /walk|wandel/i;
// The coach's cue; a walk ("Walk", "Brisk walk") follows its length in a sentence: no capital.
const cueText = ({ cue }) => (cue && WALKING.test(cue) ? cue.charAt(0).toLowerCase() + cue.slice(1) : cue);

// What to do, in a few words: the coach's own cue, else how hard with the sport's verb.
function action(step, level, sport) {
  if (step.kind === "rest") return cueText(step) || t("rest");
  if (restful(step, sport)) return cueText(step) || { run: t("easy jogging"), bike: t("easy spinning"), swim: t("easy swimming") }[sport] || t("easy");
  if (level > 2) return inLanguage(reading.feel.words)[level - 1] || "";
  if (sport === "run" && WALKING.test(step.cue || "")) return cueText(step);
  if (step.kind === "warmup") return level ? { run: t("easy running to warm up"), bike: t("easy riding to warm up"), swim: t("easy swimming to warm up") }[sport] || t("easy warm-up") : step.cue || t("warm up");
  if (step.kind === "cooldown") return level ? { run: t("easy running to cool down"), bike: t("easy riding to cool down"), swim: t("easy swimming to cool down") }[sport] || t("easy cool-down") : step.cue || t("cool down");
  if (!level) return "";
  return { run: t("easy running"), bike: t("easy riding"), swim: t("easy swimming") }[sport] || t("easy");
}

function stepText(step, sport, { length = true } = {}) {
  const what = action(step, levelOf(step, sport), sport);
  let words = what;
  // The coach's own words stay; in the water they are the exercise itself. "Easy" beside an
  // easy warm-up says nothing new.
  if (step.cue && step.cue.toLowerCase() !== what.toLowerCase() && !(EASY.test(step.cue) && what)) {
    const edge = step.kind === "warmup" || step.kind === "cooldown";
    words = what && (sport !== "swim" || edge) ? `${what}: ${step.cue}` : step.cue;
  }
  const text = [length ? lengthText(step) : "", words].filter(Boolean).join(" ");
  return step.lap ? `${text} (${t("until you press lap")})`.trim() : text;
}

// The effort from 1 to 10: what the step says itself, else its zone's; null when nothing says.
function effortOf(step, sport) {
  if (step.effort) return step.effort;
  const zone = zoneOf(step, sport);
  if (!zone) return null;
  const several = ["hr", "pace"].includes(step.target.type) ? [step.target.low, step.target.high] : [zone, zone];
  return several.map((n) => reading.feel.effort[n - 1]);
}

const feelWords = ([low, high]) => t("Feel {n} of 10", { n: span(number(low, low % 1 ? 1 : 0), number(high, high % 1 ? 1 : 0)) });

function feelText(step, sport) {
  const zone = zoneOf(step, sport);
  const parts = [];
  const effort = effortOf(step, sport);
  if (effort) {
    const talk = inLanguage(reading.feel.talk)[levelOf(step, sport) - 1];
    parts.push([feelWords(effort), talk].filter(Boolean).join(", "));
  }
  parts.push(...measures(step, zone, sport));
  if (step.cadence) {
    const range = span(step.cadence[0], step.cadence[1]);
    parts.push(sport === "run" ? t("{range} steps a minute", { range }) : t("{range} turns a minute", { range }));
  }
  return parts.join(" · ");
}

const first = (text) => text.charAt(0).toUpperCase() + text.slice(1);

// One row: when (a length or how many times), what, and how it should feel.
function rowHtml(when, what, notes) {
  const sub = notes.filter(Boolean).map((note) => `<span class="sub">${esc(note)}</span>`).join("");
  return `<li><b class="wr-when">${esc(when)}</b> <span class="wr-what"><span>${esc(first(what))}</span>${sub}</span></li>`;
}

function partHtml(part, sport) {
  if (!part.steps) return rowHtml(lengthText(part), stepText(part, sport, { length: false }) || t("your own way"), [restful(part, sport) ? "" : feelText(part, sport)]);
  const steps = part.steps.filter((s) => s.seconds !== 0);
  const work = steps.filter((s) => !restful(s, sport));
  const what = steps.map((s) => stepText(s, sport)).join(t(", then "));
  // Several kinds of work in one round: each says which one it is about.
  const notes = [...new Set(work.map((s) => {
    const text = feelText(s, sport);
    return text && work.length > 1 ? `${lengthText(s)}: ${text}` : text;
  }))];
  return rowHtml(t("{n} times", { n: part.times }), what, notes);
}

// Only to draw a block given as a distance next to one given as a time.
const SECONDS_A_METRE = { swim: 1.3, other: 0.35 };

// The blocks to scale: a step's time, or its distance at an even speed.
function barHtml(parts, sport) {
  const flat = parts.flatMap((p) => (p.steps ? Array.from({ length: Math.min(p.times, 60) }, () => p.steps).flat() : [p]));
  if (flat.length < 2) return "";
  const size = (s) => s.seconds || Math.round((s.metres || 0) * SECONDS_A_METRE[sport === "swim" ? "swim" : "other"]) || 1;
  const blocks = flat.map((s) => {
    const zone = restful(s, sport) ? 1 : levelOf(s, sport) || 1;
    return `<i class="wr-z${zone}" style="flex:${size(s)}"></i>`;
  });
  return `<div class="wr-bar" aria-hidden="true">${blocks.join("")}</div>`;
}

/** The workout in plain words, or "" when it cannot be read that way. */
export function readHtml(description, sport) {
  const found = reading && readWorkout(description);
  if (!found) return "";
  const kind = sportOf(sport);
  const intro = found.intro.length ? `<p>${found.intro.map(esc).join("<br>")}</p>` : "";
  return `${intro}${barHtml(found.parts, kind)}<ol class="wr-steps">${found.parts.map((p) => partHtml(p, kind)).join("")}</ol>`;
}

/** The workout in one line, for a closed row; "" when it cannot be read that way. */
export function readLine(description, sport) {
  const found = reading && readWorkout(description);
  if (!found) return "";
  const kind = sportOf(sport);
  return found.parts
    .map((p) => (p.steps
      ? `${t("{n} times", { n: p.times })} ${p.steps.filter((s) => !restful(s, kind)).map((s) => stepText(s, kind)).join(" + ")}`
      : stepText(p, kind)))
    .join(" · ");
}

// A few accelerations in an easy run do not make it a hard one: work of at most half a minute
// at a time and less than five minutes together says nothing about the whole.
const BURST_S = 30;
const BURSTS_S = 300;

/** How the hardest part should feel: "Feel 7 of 10"; "" when nothing says so. */
export function hardestFeel(description, sport) {
  const found = reading && readWorkout(description);
  if (!found) return "";
  const kind = sportOf(sport);
  const work = found.parts.flatMap((p) => (p.steps || [p]).map((s) => ({ ...s, rounds: p.steps ? p.times : 1 }))).filter((s) => !restful(s, kind));
  const bursts = work.filter((s) => s.seconds && s.seconds <= BURST_S);
  const few = bursts.length < work.length && bursts.reduce((sum, s) => sum + s.seconds * s.rounds, 0) < BURSTS_S;
  const efforts = (few ? work.filter((s) => !bursts.includes(s)) : work).map((s) => effortOf(s, kind));
  // A step that does not say how hard it is may be the hardest: then nothing is claimed.
  if (!efforts.length || efforts.includes(null)) return "";
  const hardest = efforts.reduce((a, b) => (b[1] > a[1] ? b : a));
  return feelWords(hardest);
}

/** A workout's name without shorthand: "Intervals 4x8'" is "Intervals, 4 times 8 minutes".
 * Only what is sure: minutes with their mark, and metres in a swim's name. */
export function plainName(name) {
  const put = (before, space, words) => (before ? (/[\p{L}\d]/u.test(before) ? `${before}, ${words}` : `${before}${space}${words}`) : words);
  let text = String(name || "").replace(/(\S)?(\s*)\b(\d+)\s?[x×]\s?(\d+)(?:\s?['′](?![\d'′])|\s?min\b)/gu, (_, before = "", space, n, m) => put(before, space, m === "1" ? t("{n} times 1 minute", { n }) : t("{n} times {m} minutes", { n, m })));
  if (/swim|zwem/i.test(text)) text = text.replace(/(\S)?(\s*)\b(\d+)[x×](\d{2,4})(?=\s*(?:m\b|$))(?:\s*m\b)?/gu, (_, before = "", space, n, m) => put(before, space, t("{n} times {m} metres", { n, m })));
  return text.replace(/\b(\d+)['′](?![\d'′])/g, (_, m) => t("{n} min", { n: m }));
}
