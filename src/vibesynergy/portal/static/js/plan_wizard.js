// The plan wizard (#1189): a few plain questions about where the athlete starts, one a screen,
// and a summary of all answers. It stands on its own: no account, no archive, no request. The
// page hands it the answers it starts with (`start`, the shape of `GET plan/start-answers`; all
// "unknown" is fine), what to do with the outcome (`save`) and, when it can, how to keep a
// threshold and how to work one out from a result.
//
// Only what is unknown is asked; who has every answer lands on the summary. An answer says where
// it comes from, and an estimate that it is one. "I don't know" is an answer: the plan then
// starts with care. What was recorded is left to the server to read: only an answer of the
// athlete's own, and an estimate they let stand, goes into the outcome.
import { chipsHtml, chipValues, DAYS, toggleChip } from "./chips.js";
import { distance, distanceUnit, esc, hoursMinutes, number, typedNumber, userDate } from "./format.js";
import { N, t } from "./i18n.js";
import { ENTER_NUMBER, HINTS, METRIC_NAMES, parseValue, UNITS, valueText } from "./zones_notice.js";

export const STEPS = ["week", "longest", "faster", "threshold", "days", "strength"];
export const SUMMARY = "summary";
const MOST = { week: 40 * 60, longest: 24 * 60 }; // input limits in minutes, as the server's
const HOURS = { min: 1, max: 40 };
const PACE = "threshold.run.threshold_pace";
const ESTIMATED = "estimated"; // in the given answers: the threshold pace was worked out
const OFTEN = [["never", N("Never")], ["sometimes", N("Now and then")], ["weekly", N("Every week")]];
const RESULTS = [[5000], [10000], [21097.5, N("Half marathon")], [42195, N("Marathon")]];

const TITLES = {
  week: N("How much do you train now?"),
  longest: N("What was your longest session of the last month?"),
  faster: N("How often do you train faster?"),
  threshold: N("Do you know your threshold, or do you have a recent result?"),
  days: N("When can you train?"),
  strength: N("Do you want strength training with it?"),
};
const HELP = {
  week: N("The time in a usual week, all sessions together."),
  longest: N("One session, without a break of hours."),
  faster: N("Intervals, a tempo run, a climb at full effort: work where talking no longer goes well."),
  threshold: N("This sets how fast or how hard your sessions are. Without it your plan goes by feel, and that works too."),
  days: N("The other days are rest days."),
};
const NAMES = {
  week: N("Usual week"), longest: N("Longest session"), faster: N("Faster training"),
  threshold: N("Thresholds"), days: N("Days and time"), strength: N("Strength training"),
};
const SPORTS = { run: N("Running"), ride: N("Cycling"), swim: N("Swimming") };

const roundDistance = (metres) => distance(metres, distanceUnit() === "km" && metres % 1000 === 0 ? 0 : 1);
const nameOf = (sport) => t(SPORTS[sport]);
const sportsOf = (start) => Object.keys(start.sports);

// --- what is known -------------------------------------------------------------------------

const FIELD = { week: "week", longest: "longest", faster: "quality" };

/** The item of `start` behind a key ("week.run", "faster.ride", "threshold.run.lthr", "days"). */
function itemOf(start, key) {
  const [what, sport, metric] = key.split(".");
  if (what === "threshold") return start.sports[sport].thresholds[metric];
  if (what === "long") return start.sports[sport].long_days;
  if (sport) return start.sports[sport][FIELD[what]];
  return start[{ days: "training_days", hours: "hours_max", strength: "strength" }[what]];
}

/** The keys a step asks. */
export function keysOf(start, step) {
  const sports = sportsOf(start);
  if (step === "threshold") return sports.flatMap((s) => Object.keys(start.sports[s].thresholds).map((m) => `threshold.${s}.${m}`));
  if (step === "days") return ["days", ...sports.filter((s) => start.sports[s].long_days).map((s) => `long.${s}`), "hours"];
  if (step === "strength") return ["strength"];
  return sports.map((s) => `${step}.${s}`);
}

const unknown = (item) => !item || item.from === "unknown";
const startValue = (key, item) => (unknown(item) ? null : key.startsWith("faster.") ? item.often ?? null : item.value);
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b)
  || (typeof a === "number" && typeof b === "number" && Math.round(a) === Math.round(b));

/** The value that counts now: the athlete's own answer here, else the one it started with. */
export function valueOf(start, given, key) {
  return key in given ? given[key] : startValue(key, itemOf(start, key));
}

/** `given` with an answer in it. The value it started with is no new answer. */
export function answer(start, given, key, value) {
  const { [key]: _, ...rest } = given;
  const item = itemOf(start, key);
  if (!unknown(item) && same(value, startValue(key, item))) return rest;
  return { ...rest, [key]: value };
}

/** Which questions to ask first. Without a threshold, a long day or strength a plan is made just
 * as well, so those alone are no reason to ask; the summary shows them. */
export function openSteps(start) {
  const open = (step) => keysOf(start, step).some((key) => !key.startsWith("long.") && unknown(itemOf(start, key)));
  if (!["week", "longest", "faster", "days"].some(open)) return [];
  return STEPS.filter((step) => (step === "threshold" ? keysOf(start, step).every((key) => unknown(itemOf(start, key))) : open(step)));
}

const minutesOf = (start, sport, often) => (often === null ? null : start.sports[sport].faster[often]);

/** What was recorded, when the answer differs a lot from it: by more than the knowledge base
 * lets that length grow in one step (`steps`, from the server). */
export function difference(start, given, key) {
  const [what, sport] = key.split(".");
  if (!FIELD[what]) return null;
  const item = itemOf(start, key);
  if (!(key in given)) return item.recorded ?? null;
  const seen = item.from === "answered" ? item.recorded : item;
  if (unknown(seen) || seen.value === null) return null;
  const value = what === "faster" ? minutesOf(start, sport, given[key]) : given[key];
  if (value === null) return seen.value > 0 ? seen : null;
  const [low, high] = [value, seen.value].sort((a, b) => a - b);
  const [growth, step] = start.sports[sport].steps[FIELD[what]];
  return high > Math.max(low * (1 + growth), low + step) ? seen : null;
}

/** What the page saves. `starting_point` as the plan's setting has it; the others only when the
 * athlete answered them here. */
export function outcome(start, given) {
  const point = { day: start.day };
  for (const sport of sportsOf(start)) {
    const said = {};
    for (const what of ["longest", "week", "faster"]) {
      const key = `${what}.${sport}`;
      const item = itemOf(start, key);
      const read = item.from === "known" && what !== "faster";
      if (!(key in given) && read) continue; // recorded: the plan reads it itself
      const often = what === "faster" ? valueOf(start, given, key) : null;
      const own = what !== "faster" ? valueOf(start, given, key) : minutesOf(start, sport, often);
      // Hard work every week, and it was seen: as long as it was.
      const seen = often === "weekly" && !(key in given) ? item.value : 0;
      said[FIELD[what]] = own === null ? null : Math.max(own, seen);
    }
    if (Object.keys(said).length) point[sport] = said;
  }
  const out = { starting_point: point };
  if (given.days) out.training_days = given.days;
  if ("hours" in given && given.hours !== null) out.hours_max = given.hours;
  if (typeof given.strength === "boolean") out.strength = given.strength;
  // "No preference" is only worth sending where there was one.
  const chosen = (key) => key in given && (given[key]?.length || !unknown(itemOf(start, key)));
  const long = Object.fromEntries(sportsOf(start).filter((s) => chosen(`long.${s}`)).map((s) => [s, given[`long.${s}`] ?? []]));
  if (Object.keys(long).length) out.long_days = long;
  const thresholds = Object.entries(given).filter(([key]) => key.startsWith("threshold."))
    .map(([key, value]) => ({ sport: key.split(".")[1], metric: key.split(".")[2], value, method: key === PACE && given[ESTIMATED] ? "estimate" : "manual" }));
  if (thresholds.length) out.thresholds = thresholds;
  return out;
}

// --- words -----------------------------------------------------------------------------------

/** Where a value comes from. An estimate always says that it is one. */
export function sourceText(item, key = "") {
  if (unknown(item)) return "";
  const on = item.on ? userDate(item.on) : "";
  if (item.from === "answered") return t("your answer of {date}", { date: userDate(item.day) });
  if (item.basis === "setting") return t("from your settings");
  if (item.basis === "race") return t("estimated from your race over {distance} on {date}", { distance: roundDistance(item.distance_m), date: on });
  if (item.basis === "threshold") {
    if (item.from === "estimated") return on ? t("an estimate of {date}, not measured", { date: on }) : t("an estimate, not measured");
    return on ? t("set on {date}", { date: on }) : t("from your thresholds");
  }
  if (item.from === "estimated") return t("estimated from your recordings of the last month");
  if (key.startsWith("week.")) return t("from your last four weeks");
  return on ? t("from your training on {date}", { date: on }) : t("from your last month");
}

const givenText = (given, key) => {
  if (given[key] === null) return "";
  return key === PACE && given[ESTIMATED] ? t("an estimate, not measured") : t("your answer");
};

const daysText = (days) => days.map((d) => t(DAYS[d])).join(", ");

function valueWords(start, key, value) {
  const [what, , metric] = key.split(".");
  if (value === null || (Array.isArray(value) && !value.length)) {
    if (what === "threshold") return t("not known");
    if (what === "long" || what === "days") return t("No preference");
    if (what === "hours" || what === "strength") return t("what fits the method");
    return t("I don't know: your plan starts with care");
  }
  if (what === "threshold") return valueText(metric, value);
  if (what === "faster") return t(OFTEN.find(([id]) => id === value)[1]);
  if (what === "hours") return t("{n} hours", { n: number(value, value % 1 ? 1 : 0) });
  if (what === "strength") return value ? t("yes") : t("no");
  if (Array.isArray(value)) return daysText(value);
  return hoursMinutes(value * 60);
}

function differenceText(start, given, key) {
  const seen = difference(start, given, key);
  if (!seen) return "";
  const value = key.startsWith("faster.") ? t("{time} of hard work in one session", { time: hoursMinutes(seen.value * 60) }) : hoursMinutes(seen.value * 60);
  return t("That differs a lot from what was recorded: {value} ({source}). Your answer counts.", { value, source: sourceText(seen, key) });
}

const labelOf = (start, key) => {
  const [what, sport, metric] = key.split(".");
  const several = sportsOf(start).length > 1;
  if (what === "threshold") return several ? `${nameOf(sport)}: ${t(METRIC_NAMES[metric])}` : t(METRIC_NAMES[metric]);
  if (what === "long") return several ? t("Day for the long session: {sport}", { sport: nameOf(sport) }) : t("Day for the long session");
  if (what === "days") return t("Training days");
  if (what === "hours") return t("Most time a week");
  return several && sport ? nameOf(sport) : t(NAMES[what]);
};

// --- the screens -----------------------------------------------------------------------------

const idOf = (key) => `wizard-${key.replaceAll(".", "-")}`;
const sourceHtml = (start, given, key) => {
  const item = itemOf(start, key);
  const words = key in given ? (key === PACE ? givenText(given, key) : "") : sourceText(item, key);
  return words ? `<span class="sub">${esc(words)}</span>` : "";
};

function timeHtml(start, given, key) {
  const id = idOf(key);
  const value = valueOf(start, given, key);
  const total = value === null ? null : Math.round(value);
  const dont = value === null && (key in given || itemOf(start, key).from === "answered");
  const part = (name, text, shown) => `<label for="${id}-${name}"><span>${esc(text)}</span><input class="btn" id="${id}-${name}" data-part="${name}" type="text" inputmode="decimal" autocomplete="off" maxlength="5" value="${esc(shown)}" aria-describedby="${id}-about"${dont ? " disabled" : ""}></label>`;
  return `<fieldset class="wizard-ask" data-time="${esc(key)}"><legend>${esc(labelOf(start, key))}</legend>
    <div class="wizard-time">${part("h", t("hours"), total === null ? "" : Math.floor(total / 60))}${part("m", t("minutes"), total === null ? "" : total % 60)}</div>
    <p class="wizard-about" id="${id}-about">${sourceHtml(start, given, key)}</p>
    <label class="check"><input type="checkbox" data-dont${dont ? " checked" : ""}> ${esc(t("I don't know"))}</label>
    <p class="wizard-diff" role="status" data-diff>${esc(differenceText(start, given, key))}</p>
    <p class="error" role="alert" data-error></p></fieldset>`;
}

function radiosHtml(start, given, key, options) {
  const id = idOf(key);
  const value = valueOf(start, given, key);
  const dont = value === null && (key in given || itemOf(start, key)?.from === "answered");
  const radio = (v, text, on) => `<label class="check"><input type="radio" name="${id}" value="${v}"${on ? " checked" : ""}> ${esc(text)}</label>`;
  return `<fieldset class="wizard-ask" data-radios="${esc(key)}"><legend>${esc(labelOf(start, key))}</legend>
    ${options.map(([v, text]) => radio(v, t(text), String(value) === String(v))).join("")}${radio("", t("I don't know"), dont)}
    <p class="wizard-about">${sourceHtml(start, given, key)}</p>
    <p class="wizard-diff" role="status" data-diff>${esc(differenceText(start, given, key))}</p></fieldset>`;
}

function thresholdHtml(start, given, key) {
  const id = idOf(key);
  const metric = key.split(".")[2];
  const value = valueOf(start, given, key);
  const unit = metric === "threshold_pace" ? `/${distanceUnit()}` : t(UNITS[metric] || "");
  const hint = HINTS[metric] ? t(HINTS[metric], { unit: distanceUnit() }) : "";
  return `<div class="wizard-ask" data-threshold="${esc(key)}"><p><strong>${esc(labelOf(start, key))}</strong>: <span data-now>${esc(valueWords(start, key, value))}</span> <span data-source>${sourceHtml(start, given, key)}</span></p>
    <div class="wizard-set"><div class="field"><label for="${id}">${esc(t("New value ({unit})", { unit }))}</label>
      <input class="btn" id="${id}" type="text" autocomplete="off" maxlength="8"${hint ? ` aria-describedby="${id}-hint"` : ""}></div>
      <button class="btn" type="button" data-keep>${esc(t("Save"))}<span class="visually-hidden"> ${esc(labelOf(start, key))}</span></button></div>
    ${hint ? `<p class="sub" id="${id}-hint">${esc(hint)}</p>` : ""}
    <p role="status" data-said></p><p class="error" role="alert" data-error></p></div>`;
}

function resultHtml() {
  const part = (name, text) => `<label for="wizard-result-${name}"><span>${esc(text)}</span><input class="btn" id="wizard-result-${name}" data-part="${name}" type="text" inputmode="numeric" autocomplete="off" maxlength="3"></label>`;
  return `<details class="wizard-ask" name="wizard-more" data-result><summary>${esc(t("Work it out from a recent run"))}</summary>
    <p class="sub">${esc(t("A race or a run at full effort of the last three months. It gives an estimate of your threshold pace."))}</p>
    <div class="field"><label for="wizard-result-metres">${esc(t("Distance"))}</label><select class="btn" id="wizard-result-metres">${RESULTS.map(([m, text]) => `<option value="${m}">${esc(text ? t(text) : roundDistance(m))}</option>`).join("")}</select></div>
    <div class="wizard-time">${part("h", t("hours"))}${part("m", t("minutes"))}${part("s", t("seconds"))}</div>
    <p><button class="btn" type="button" data-work>${esc(t("Work it out"))}</button></p>
    <p class="error" role="alert" data-error></p></details>`;
}

function daysHtml(start, given) {
  const chips = (key, more) => `<div class="wizard-ask">${chipsHtml(key.replace(".", "-"), valueOf(start, given, key) ?? [], { legend: labelOf(start, key), ...more })}<p class="wizard-about">${sourceHtml(start, given, key)}</p></div>`;
  const hours = valueOf(start, given, "hours");
  return `${keysOf(start, "days").filter((key) => key !== "hours").map((key) => chips(key, {})).join("")}
    <p class="error" role="alert" data-days-error></p>
    <div class="wizard-ask"><div class="field"><label for="wizard-hours">${esc(t("Most hours a week"))}</label>
      <input class="btn" id="wizard-hours" type="text" inputmode="decimal" autocomplete="off" maxlength="5" value="${esc(hours === null ? "" : number(hours, hours % 1 ? 1 : 0))}" aria-describedby="wizard-hours-about"></div>
      <p class="wizard-about" id="wizard-hours-about">${sourceHtml(start, given, "hours") || `<span class="sub">${esc(t("Leave it empty if you don't know."))}</span>`}</p>
      <p class="error" role="alert" data-hours-error></p></div>`;
}

function limitsHtml(start, limitsHref) {
  const rows = start.limits?.value || [];
  const list = rows.length
    ? `<p>${esc(t("Your plan takes this into account:"))}</p><ul>${rows.map((r) => `<li>${esc(r.text)}</li>`).join("")}</ul>`
    : `<p>${esc(t("Is there anything your plan must take into account, such as an injury?"))}</p>`;
  return limitsHref || rows.length ? `<div class="wizard-ask">${list}${limitsHref ? `<p><a href="${esc(limitsHref)}">${esc(t("Your limits"))}</a></p>` : ""}</div>` : "";
}

/** One question. `at`: its place among the ones asked, or null when it is changed from the summary. */
export function stepHtml(start, given, step, { place = null, count = 0, limitsHref = "", canWork = false } = {}) {
  const asked = place !== null;
  const body = {
    week: () => keysOf(start, step).map((key) => timeHtml(start, given, key)).join(""),
    longest: () => keysOf(start, step).map((key) => timeHtml(start, given, key)).join(""),
    faster: () => keysOf(start, step).map((key) => radiosHtml(start, given, key, OFTEN)).join(""),
    threshold: () => keysOf(start, step).map((key) => thresholdHtml(start, given, key)).join("") + (canWork && start.sports.run ? resultHtml() : ""),
    days: () => daysHtml(start, given),
    strength: () => radiosHtml(start, given, "strength", [["true", N("yes")], ["false", N("no")]]) + limitsHtml(start, limitsHref),
  }[step]();
  return `<form class="wizard" data-dirty-key="plan-wizard" data-step="${step}" novalidate>
    ${asked ? `<p class="sub">${esc(t("Question {n} of {count}", { n: place + 1, count }))}</p><progress max="${count}" value="${place + 1}" aria-hidden="true"></progress>` : ""}
    <h3 tabindex="-1">${esc(t(TITLES[step]))}</h3>
    ${HELP[step] ? `<p class="sub">${esc(t(HELP[step]))}</p>` : ""}${body}
    <p class="actions">${asked && !place ? "" : `<button class="btn" type="button" data-back>${esc(asked ? t("Previous") : t("Cancel"))}</button>`}
      <button class="btn primary" type="submit">${esc(asked ? t("Next") : t("Keep this answer"))}</button></p></form>`;
}

/** All answers, each with where it comes from and a way to change it. */
export function summaryHtml(start, given, { saveText = N("Go on"), hasSave = true } = {}) {
  const row = (key, _, keys) => {
    const words = key in given ? givenText(given, key) : sourceText(itemOf(start, key), key);
    const diff = differenceText(start, given, key);
    const single = keys.length === 1;
    return `<li>${single ? "" : `<span class="wizard-what">${esc(labelOf(start, key))}</span> `}<strong>${esc(valueWords(start, key, valueOf(start, given, key)))}</strong>${words ? ` <span class="sub">${esc(words)}</span>` : ""}${diff ? `<br><span class="wizard-diff">${esc(diff)}</span>` : ""}</li>`;
  };
  const limits = (start.limits?.value || []).map((r) => `<li><span class="wizard-what">${esc(t("Taken into account"))}</span> <strong>${esc(r.text)}</strong></li>`).join("");
  return `<div class="wizard" data-step="${SUMMARY}"><h3 tabindex="-1">${esc(t("This is where you start"))}</h3>
    <p class="sub">${esc(t("Right? Then go on. You can change every line."))}</p>
    ${STEPS.map((step) => `<section class="wizard-line"><div><h4>${esc(t(NAMES[step]))}</h4><ul>${keysOf(start, step).map(row).join("")}${step === "strength" ? limits : ""}</ul></div>
      <button class="btn" type="button" data-change="${step}">${esc(t("Change"))}<span class="visually-hidden">: ${esc(t(NAMES[step]))}</span></button></section>`).join("")}
    ${hasSave ? `<p class="actions"><button class="btn primary" type="button" data-save>${esc(t(saveText))}</button></p>` : ""}
    <p class="error" role="alert" data-error></p></div>`;
}

// --- reading what was filled in ------------------------------------------------------------

const wrong = (el, line, text) => {
  line.textContent = text;
  if (!line.id) line.id = `${el.id}-error`;
  el.setAttribute("aria-invalid", "true");
  el.setAttribute("aria-errormessage", line.id);
  return el;
};
const clean = (root) => {
  for (const line of root.querySelectorAll(".error")) line.textContent = "";
  for (const el of root.querySelectorAll("[aria-invalid]")) {
    el.removeAttribute("aria-invalid");
    el.removeAttribute("aria-errormessage");
  }
};

/** Whole minutes from the typed hours and minutes; null when both are empty, NaN when they make
 * no time from 0 to `most`. */
export function typedMinutes(hours, minutes, most) {
  if (!String(hours).trim() && !String(minutes).trim()) return null;
  const [h, m] = [hours, minutes].map((text) => typedNumber(text, { min: 0, max: most }) ?? 0);
  const total = Math.round(h * 60 + m);
  return h >= 0 && m >= 0 && total <= most ? total : NaN;
}

function readTime(box) {
  if (box.querySelector("[data-dont]").checked) return null;
  const part = (name) => box.querySelector(`[data-part="${name}"]`).value;
  return typedMinutes(part("h"), part("m"), MOST[box.dataset.time.split(".")[0]]);
}

function readRadios(box) {
  const picked = box.querySelector("input:checked")?.value || null;
  return box.dataset.radios === "strength" && picked ? picked === "true" : picked;
}

/** The answers on the screen over `given`, or the first field that is wrong. */
function read(form, start, given) {
  clean(form);
  let out = given;
  let bad = null;
  const put = (key, value) => { out = answer(start, out, key, value); };
  for (const box of form.querySelectorAll("[data-time]")) {
    const value = readTime(box);
    if (Number.isNaN(value)) bad ??= wrong(box.querySelector("input"), box.querySelector("[data-error]"), t("Fill in a time of at most {n} hours.", { n: MOST[box.dataset.time.split(".")[0]] / 60 }));
    else put(box.dataset.time, value);
  }
  for (const box of form.querySelectorAll("[data-radios]")) put(box.dataset.radios, readRadios(box));
  for (const box of form.querySelectorAll("[data-threshold]")) {
    const field = box.querySelector("input");
    if (field.value.trim()) bad ??= wrong(field, box.querySelector("[data-error]"), t("Save this value first, or empty the field."));
  }
  if (form.dataset.step === "days") {
    const days = chipValues(form, "days").map(Number);
    if (days.length === 1) {
      bad = form.querySelector('[data-chips="days"] button');
      form.querySelector("[data-days-error]").textContent = t("Choose at least two days.");
    }
    for (const key of keysOf(start, "days").filter((k) => k !== "hours")) {
      const picked = chipValues(form, key.replace(".", "-")).map(Number);
      put(key, picked.length ? picked : null);
    }
    const field = form.querySelector("#wizard-hours");
    const hours = typedNumber(field.value, HOURS);
    if (hours !== null && !(hours >= HOURS.min && hours <= HOURS.max)) bad ??= wrong(field, form.querySelector("[data-hours-error]"), t("Fill in {min} to {max} hours.", HOURS));
    else put("hours", hours);
  }
  return { given: out, bad };
}

/**
 * Show the wizard in `host`.
 * `start`: the answers it starts with. `kept`: what `onChange` gave before (a reload).
 * `save(outcome)`: what the button on the summary does; a promise it waits for. `saveText`: what
 * that button says. `saveThreshold({sport, metric, value, method})`: keeps a threshold at once;
 * without it the value is part of the outcome only. `fromResult({metres, seconds})`: the
 * threshold pace in seconds per km, or null. `errorText(error)`: what to say when one fails.
 * `limitsHref`: where the athlete's limits are. `focus`: whether to take the focus at the start.
 */
export function mountWizard(host, { start, kept = null, onChange = () => {}, save = null, saveText, saveThreshold = null, fromResult = null, errorText = () => t("That did not work. Try again."), limitsHref = "", focus = false }) {
  const steps = openSteps(start);
  let given = Object.fromEntries(Object.entries(kept?.given || {}).filter(([key]) => key === ESTIMATED || STEPS.some((step) => keysOf(start, step).includes(key))));
  let asking = steps.length > 0; // on the way through the questions, else changing one of them
  let at = steps[0] || SUMMARY;
  if (kept && (kept.at === SUMMARY || STEPS.includes(kept.at))) {
    at = kept.at;
    asking = Boolean(kept.asking) && steps.includes(at);
  }
  let busy = false;

  const draw = (focusOn = "h3") => {
    host.innerHTML = at === SUMMARY
      ? summaryHtml(start, given, { saveText, hasSave: Boolean(save) })
      : stepHtml(start, given, at, { place: asking ? steps.indexOf(at) : null, count: steps.length, limitsHref, canWork: Boolean(fromResult) });
    if (focusOn) host.querySelector(focusOn)?.focus();
    onChange({ given, at, asking });
  };
  const go = (step, focusOn) => {
    at = step;
    if (step === SUMMARY) asking = false;
    draw(focusOn);
  };

  async function waiting(button, line, work) {
    if (busy) return;
    busy = true;
    button.setAttribute("aria-disabled", "true");
    try {
      await work();
    } catch (error) {
      if (line.isConnected) line.textContent = errorText(error);
    } finally {
      busy = false;
      button.removeAttribute("aria-disabled");
    }
  }

  function keepThreshold(box) {
    const field = box.querySelector("input");
    const line = box.querySelector("[data-error]");
    const [, sport, metric] = box.dataset.threshold.split(".");
    clean(box);
    const value = parseValue(metric, field.value);
    if (value === null) return void wrong(field, line, t(HINTS[metric] || ENTER_NUMBER, { unit: distanceUnit() })).focus();
    const method = field.value === box.dataset.estimate ? "estimate" : "manual";
    waiting(box.querySelector("[data-keep]"), line, async () => {
      await saveThreshold?.({ sport, metric, value, method });
      given = { ...given, [box.dataset.threshold]: value };
      if (box.dataset.threshold === PACE) given[ESTIMATED] = method === "estimate";
      onChange({ given, at, asking });
      box.querySelector("[data-now]").textContent = valueText(metric, value);
      box.querySelector("[data-source]").textContent = method === "estimate" ? t("an estimate, not measured") : "";
      box.querySelector("[data-said]").textContent = t("Saved");
      field.value = "";
    });
  }

  function workOut(box) {
    const line = box.querySelector("[data-error]");
    clean(box);
    const part = (name) => typedNumber(box.querySelector(`[data-part="${name}"]`).value) ?? 0;
    const seconds = part("h") * 3600 + part("m") * 60 + part("s");
    const first = box.querySelector("[data-part]");
    if (!(seconds > 0)) return void wrong(first, line, t("Fill in your time.")).focus();
    waiting(box.querySelector("[data-work]"), line, async () => {
      const found = await fromResult({ metres: Number(box.querySelector("select").value), seconds });
      if (!found) return void wrong(first, line, t("This time gives no estimate. Check it, or go by feel."));
      const target = host.querySelector(`[data-threshold="${PACE}"]`);
      const field = target.querySelector("input");
      field.value = valueText("threshold_pace", found).split(" ")[0];
      target.dataset.estimate = field.value;
      target.querySelector("[data-said]").textContent = t("Estimated from your run. Save it to use it.");
      field.focus();
    });
  }

  host.onclick = (event) => {
    if (toggleChip(event, (line) => { const el = host.querySelector("[data-days-error]"); if (el) el.textContent = line; })) return;
    const button = event.target.closest("button");
    if (!button) return;
    // The second half of a double click lands on the next screen: it is no answer to it.
    if (event.detail > 1 && (button.type === "submit" || button.matches("[data-save], [data-back], [data-change]"))) return void event.preventDefault();
    if (button.matches("[data-change]")) return go(button.dataset.change);
    if (button.matches("[data-back]")) return asking ? go(steps[steps.indexOf(at) - 1]) : go(SUMMARY, `[data-change="${at}"]`);
    if (button.matches("[data-keep]")) return keepThreshold(button.closest("[data-threshold]"));
    if (button.matches("[data-work]")) return workOut(button.closest("[data-result]"));
    if (button.matches("[data-save]")) waiting(button, host.querySelector("[data-error]"), () => { host.querySelector("[data-error]").textContent = ""; return save(outcome(start, given)); });
  };
  host.onsubmit = (event) => {
    event.preventDefault();
    if (busy) return;
    const found = read(event.target, start, given);
    if (found.bad) return void found.bad.focus();
    given = found.given;
    const next = asking ? steps[steps.indexOf(at) + 1] : null;
    go(next || SUMMARY, asking ? "h3" : `[data-change="${at}"]`);
  };
  host.onkeydown = (event) => {
    if (event.key !== "Enter") return;
    const box = event.target.closest("[data-threshold]");
    const result = event.target.closest("[data-result] input");
    if (!(box && event.target.matches("input")) && !result) return;
    event.preventDefault();
    if (box) keepThreshold(box);
    else workOut(result.closest("[data-result]"));
  };
  host.onchange = (event) => {
    const box = event.target.closest("[data-time], [data-radios]");
    if (!box) return;
    if (event.target.matches("[data-dont]")) for (const el of box.querySelectorAll("[data-part]")) el.disabled = event.target.checked;
    const key = box.dataset.time || box.dataset.radios;
    const value = box.dataset.time ? readTime(box) : readRadios(box);
    if (Number.isNaN(value)) return;
    const now = answer(start, given, key, value);
    box.querySelector("[data-diff]").textContent = differenceText(start, now, key);
    const about = box.querySelector(".wizard-about");
    about.innerHTML = sourceHtml(start, now, key);
  };
  draw(focus ? "h3" : null);
  return { outcome: () => outcome(start, given) };
}
