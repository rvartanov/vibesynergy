// Display formatting. The API sends SI values (s, m, kg, m/s); pages show them here, in the
// chosen localisation (#436): Settings → System → Localisation picks a region that fills every
// part (date order, clock, first weekday, decimal separator, distance, elevation, temperature,
// wind, weight, height), and each part can be set on its own. core/localisation.py is the
// server's twin and has the same regions.
import { language, locale, t } from "./i18n.js";

const NL = { region: "nl", date_order: "dmy", clock: "24", week_start: "mon", decimal: "comma", distance: "km", elevation: "m", temperature: "c", wind: "kmh", weight: "kg", height: "cm" };
export const REGION_DEFAULTS = {
  nl: NL,
  de: { ...NL, region: "de" },
  uk: { ...NL, region: "uk", decimal: "point", distance: "mi", wind: "mph" },
  us: { region: "us", date_order: "mdy", clock: "12", week_start: "sun", decimal: "point", distance: "mi", elevation: "ft", temperature: "f", wind: "mph", weight: "lb", height: "in" },
};
export const REGIONS = Object.keys(REGION_DEFAULTS);
export const LOCALISATION_PARTS = {
  date_order: ["dmy", "mdy"],
  clock: ["24", "12"],
  week_start: ["mon", "sun"],
  decimal: ["comma", "point"],
  distance: ["km", "mi"],
  elevation: ["m", "ft"],
  temperature: ["c", "f"],
  wind: ["kmh", "ms", "kn", "bft", "mph"],
  weight: ["kg", "lb"],
  height: ["cm", "in"],
};
const M_PER_MILE = 1609.344;
const M_PER_FOOT = 0.3048;
const KG_PER_LB = 0.45359237;
const CM_PER_INCH = 2.54;
const SI_PER_UNIT = { km: 1000, mi: M_PER_MILE, m: 1, ft: M_PER_FOOT, kg: 1, lb: KG_PER_LB, cm: 1, in: CM_PER_INCH };

// The parts in use. Until a region is chosen (`chosen` false) the decimal separator follows
// the language, as it did before.
let loc = { ...NL };
let decimalChosen = false;

export function setLocalisation(next) {
  if (!next || typeof next !== "object") return;
  const base = REGION_DEFAULTS[next.region] || NL;
  loc = { ...base };
  for (const [part, values] of Object.entries(LOCALISATION_PARTS)) {
    if (values.includes(next[part])) loc[part] = next[part];
  }
  decimalChosen = next.chosen !== false;
}

export function localisation() {
  return { ...loc };
}

// The parts a region fills, with `custom` over them.
export function regionParts(region, custom = {}) {
  return { ...(REGION_DEFAULTS[region] || NL), ...custom, region: REGION_DEFAULTS[region] ? region : "nl" };
}

function numberLocale() {
  if (!decimalChosen) return locale();
  return loc.decimal === "point" ? "en-US" : "nl-NL";
}

const formats = new Map();
function nf(digits) {
  const tag = numberLocale();
  const key = `${tag}:${digits}`;
  if (!formats.has(key)) {
    formats.set(key, new Intl.NumberFormat(tag, { maximumFractionDigits: digits, minimumFractionDigits: digits }));
  }
  return formats.get(key);
}

export function isNum(v) {
  return typeof v === "number" && Number.isFinite(v);
}

export function number(v, digits = 0) {
  if (!isNum(v)) return "–";
  return nf([1, 2, 4].includes(digits) ? digits : 0).format(v);
}

// A measured value as it was given: no rounding to a fixed number of decimals.
export function exactNumber(v) {
  if (!isNum(v)) return "–";
  return new Intl.NumberFormat(numberLocale(), { maximumFractionDigits: 6 }).format(v);
}

// 27000 -> "7 h 30 min"; 2700 -> "45 min"
export function hoursMinutes(seconds) {
  if (!isNum(seconds)) return "–";
  const total = Math.round(seconds / 60);
  const h = Math.floor(total / 60);
  const m = total % 60;
  return h ? t("{h} h {m} min", { h, m: String(m).padStart(2, "0") }) : t("{m} min", { m });
}

// 3723 -> "1:02:03"; 125 -> "2:05"
export function clock(seconds) {
  if (!isNum(seconds)) return "–";
  const s = Math.round(seconds);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = String(s % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${sec}` : `${m}:${sec}`;
}

// A distance in the chosen unit: "12,30 km" or "7.64 mi" (the name stays from before #436).
export function km(metres, digits = null) {
  if (!isNum(metres)) return "–";
  const amount = metres / metresPerUnit();
  return `${number(amount, digits ?? (amount < 100 ? 2 : 1))} ${loc.distance}`;
}

export const distance = km;

// The distance unit alone ("km" / "mi"), for labels and pace ("/km" / "/mi").
export function distanceUnit() {
  return loc.distance;
}

// Metres per distance unit, for pace and for a typed distance (input stays metric inside).
export function metresPerUnit() {
  return SI_PER_UNIT[loc.distance];
}

// Swim legs traditionally use metres for metric distances.
export function inputUnit(kind) {
  if (kind === "swimLeg") return loc.distance === "km" ? "m" : loc.distance;
  return loc[kind];
}

// A number in the app's own text (a stored value, "21.0975"). What a person typed goes through
// typedNumber.
export function parseDecimal(text) {
  const raw = String(text ?? "").trim();
  if (!raw) return null;
  const value = Number(raw.replace(",", "."));
  return Number.isFinite(value) ? value : NaN;
}

// The two ways to read a typed number with one group of three behind the region's thousands
// separator ("5.000" in Dutch): thousands, or a decimal typed with the other separator. Null
// when there is only one way.
function twoWays(raw) {
  const group = numberLocale().startsWith("nl") ? "." : ",";
  const [whole, rest, more] = raw.split(group);
  if (more !== undefined || !/^-?[1-9]\d{0,2}$/.test(whole) || !/^\d{3}$/.test(rest ?? "")) return null;
  return { thousands: Number(whole + rest), decimal: Number(`${whole}.${rest}`) };
}

const ANY = { min: 0, max: Infinity };

function readTyped(text, { min, max }) {
  const raw = String(text ?? "").trim();
  if (!raw) return { value: null };
  const ways = twoWays(raw);
  if (ways) {
    const fits = (v) => Math.abs(v) >= min && Math.abs(v) <= max;
    if (fits(ways.thousands) && fits(ways.decimal)) return { value: NaN, ways };
    return { value: fits(ways.decimal) ? ways.decimal : ways.thousands };
  }
  const [group, decimal] = numberLocale().startsWith("nl") ? [".", ","] : [",", "."];
  const grouped = new RegExp(`^-?[1-9]\\d{0,2}(\\${group}\\d{3})+(\\${decimal}\\d+)?$`);
  if (grouped.test(raw)) return { value: Number(raw.replaceAll(group, "").replace(decimal, ".")) };
  return { value: parseDecimal(raw) };
}

/**
 * A number a person typed: both decimal separators, and the region's thousands separator.
 * "5.000" in Dutch is 5000 where the field can hold that (`range`: the values that make sense
 * in it). When both 5000 and 5 make sense the result is NaN and `numberQuestion` asks which.
 * Null when the field is empty.
 */
export function typedNumber(text, range = ANY) {
  return readTyped(text, range).value;
}

/** The question for a typed number that can mean two things, or "". */
export function numberQuestion(text, range = ANY) {
  const { ways } = readTyped(text, range);
  if (!ways) return "";
  const plain = (v) => (numberLocale().startsWith("nl") ? String(v).replace(".", ",") : String(v));
  return t("Do you mean {a} or {b}? Type it like that.", { a: plain(ways.thousands), b: plain(ways.decimal) });
}

/** Minutes of a training that make sense. */
export const MINUTES = { min: 5, max: 6000 };

// What makes sense in a unit field, in SI.
const KIND_RANGE = {
  distance: { min: 0, max: 2000000 },
  swimLeg: { min: 10, max: 100000 },
  elevation: { min: 10, max: 20000 },
  weight: { min: 0, max: 700 },
  height: { min: 0, max: 300 },
};

function inUnit(kind, range = KIND_RANGE[kind] || ANY) {
  const scale = SI_PER_UNIT[inputUnit(kind)];
  return { min: range.min / scale, max: range.max / scale };
}

/** `numberQuestion` for a unit field; `range` in SI, as in `fromInput`. */
export function inputQuestion(kind, text, range) {
  return numberQuestion(text, inUnit(kind, range));
}

export function toInput(kind, siValue) {
  if (!isNum(siValue)) return null;
  const scale = SI_PER_UNIT[inputUnit(kind)];
  return scale === 1 ? siValue : Number((siValue / scale).toFixed(kind === "distance" || kind === "swimLeg" ? 4 : 2));
}

// Text fields accept both decimal separators, including a pasted value.
export function inputText(kind, siValue) {
  const value = toInput(kind, siValue);
  if (value === null) return "";
  return numberLocale().startsWith("nl") ? String(value).replace(".", ",") : String(value);
}

// Keep the original precision when a rounded prefill is submitted without an edit. `range`: what
// makes sense in this field, in SI, where that is not the unit's own (KIND_RANGE).
export function fromInput(kind, typedValue, original = null, range = undefined) {
  const value = isNum(typedValue) ? typedValue : typedNumber(typedValue, inUnit(kind, range));
  if (value === null) return null;
  if (isNum(original) && value === toInput(kind, original)) return original;
  const siValue = value * SI_PER_UNIT[inputUnit(kind)];
  return isNum(siValue) ? siValue : NaN;
}

// Running pace from m/s: "5:12/km" or "8:22/mi".
export function pace(metresPerSecond) {
  if (!isNum(metresPerSecond) || metresPerSecond <= 0) return "–";
  return `${clock(metresPerUnit() / metresPerSecond)}/${loc.distance}`;
}

// Speed from m/s: "25,2 km/h" or "15.7 mph".
export function speed(metresPerSecond) {
  if (!isNum(metresPerSecond)) return "–";
  return loc.distance === "mi"
    ? `${number((metresPerSecond * 3600) / M_PER_MILE, 1)} mph`
    : `${number(metresPerSecond * 3.6, 1)} ${t("km/h")}`;
}

// Climb and height above sea: "120 m" or "394 ft".
export function elevation(metres) {
  if (!isNum(metres)) return "–";
  return loc.elevation === "ft" ? `${number(metres / M_PER_FOOT)} ft` : `${number(metres)} m`;
}

// The weight unit alone ("kg" / "lb") and the kilograms in one of it, for a typed weight
// (input stays metric inside).
export function weightUnit() {
  return loc.weight;
}
export function kgPerWeightUnit() {
  return SI_PER_UNIT[loc.weight];
}

// Body weight: "72,4 kg" or "159.6 lb".
export function weight(kg, digits = 1) {
  if (!isNum(kg)) return "–";
  return `${number(kg / kgPerWeightUnit(), digits)} ${weightUnit()}`;
}

// Body height: "180 cm" or "71 in".
export function height(cm) {
  if (!isNum(cm)) return "–";
  return loc.height === "in" ? `${number(cm / CM_PER_INCH)} in` : `${number(cm)} cm`;
}

// A girth: "84,5 cm" or "33.3 in", with the centimetres in one unit for a typed or drawn one.
export function cmPerGirthUnit() {
  return SI_PER_UNIT[loc.height];
}
export function girth(cm) {
  if (!isNum(cm)) return "–";
  return `${number(cm / cmPerGirthUnit(), 1)} ${loc.height}`;
}

const UNIT_LABEL = {
  per_h: "/h",
  degC: "°C",
  m_s: "m/s",
  kg_m2: "kg/m²",
  raw: "",
  bpm: "bpm",
  ms: "ms",
  kg: "kg",
  pct: "%",
  kcal: "kcal",
  mmHg: "mmHg",
  brpm: "brpm",
  min: "min",
  ml_kg_min: "ml/kg/min",
  ml_kg_km: "ml/kg/km",
  count: "",
  score: "",
  load: "",
  score_1_5: "/5",
  score_0_10: "/10",
};

// The catalogue keeps SI unit codes; temperature deviations need a scale, not an offset.
export function metricUnit(metric, unit) {
  return metric === "sleep.skin_temp_deviation" && unit === "degC" ? "delta_degC" : unit;
}

// A value with its unit, split so the page can style the unit: {text, unit}.
export function valueParts(value, unit) {
  if (!isNum(value)) return { text: "–", unit: "" };
  if (unit === "s") return { text: hoursMinutes(value), unit: "" };
  if (unit === "m") {
    if (loc.distance === "mi") return { text: number(value / M_PER_MILE, 1), unit: "mi" };
    return value >= 1000 ? { text: number(value / 1000, 1), unit: "km" } : { text: number(value), unit: "m" };
  }
  if (unit === "kg") {
    return loc.weight === "lb" ? { text: number(value / KG_PER_LB, 1), unit: "lb" } : { text: number(value, 1), unit: "kg" };
  }
  if (unit === "cm") return { text: number(value / cmPerGirthUnit(), 1), unit: loc.height };
  if (unit === "degC" || unit === "delta_degC") {
    const converted = loc.temperature === "f" ? value * 9 / 5 + (unit === "degC" ? 32 : 0) : value;
    return { text: number(converted, Number.isInteger(converted) ? 0 : 1), unit: loc.temperature === "f" ? "°F" : "°C" };
  }
  if (unit === "pct") return { text: number(value, 1), unit: "%" };
  // Small non-whole values keep one decimal (BMI 23.4, skin temperature -0.3 °C).
  const digits = !Number.isInteger(value) && Math.abs(value) < 100 ? 1 : 0;
  return { text: number(value, digits), unit: UNIT_LABEL[unit] ?? unit ?? "" };
}

export function value(v, unit) {
  const parts = valueParts(v, unit);
  return parts.unit ? `${parts.text} ${parts.unit}` : parts.text;
}

// Dates ---------------------------------------------------------------------------------
// The ONE place for dates and times on screen (#373); core/user_datetime.py is its twin on the
// server and gives the same output. Pages never format a date themselves
// (tests/test_date_format_guard.py checks that).
// - The order and the clock follow the localisation (#436). The default (Netherlands, also
//   Germany/Europe and the UK) is day-month-year, two digits for day and month, in Dutch and
//   English alike: "12-11-2026"; the United States have "11/12/2026". Clock "19:30", or
//   "7:30 PM" with the 12-hour clock (no seconds; durations, laps and splits keep them).
// - Where the day matters (a training, a planned session, a message, an alert) the weekday goes
//   in front: shortDay / dayDateTime in lists and tight rows ("do 12-11-2026 19:30", English
//   "Thu 12-11-2026 19:30"), longDate / dayDateTime(…, {long: true}) where there is room
//   ("donderdag 12-11-2026").
// - userDate / userDateTime without a weekday where the day does not matter (a birth date, a
//   version date, a log line).
export const USER_TZ_DEFAULT = "Europe/Amsterdam";

// A missing or malformed day gives an invalid Date, never an exception: one absent date must
// not take a whole page down. The date texts below then show MISSING_DAY.
export const MISSING_DAY = "—";

export function parseDay(iso) {
  const [y, m, d] = String(iso ?? "").slice(0, 10).split("-").map(Number);
  if (!y || !m || !d) return new Date(Number.NaN);
  return new Date(Date.UTC(y, m - 1, d));
}

function validDay(iso) {
  return !Number.isNaN(parseDay(iso).getTime());
}

export function isoDay(date) {
  return date.toISOString().slice(0, 10);
}

/** Today as the person's own clock has it. Not `toISOString()`: that is the day in UTC, which
 * just after midnight is still yesterday. */
export function isoToday(d = new Date()) {
  return isoDay(new Date(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate())));
}

export function addDays(iso, days) {
  const date = parseDay(iso);
  if (Number.isNaN(date.getTime())) return "";
  date.setUTCDate(date.getUTCDate() + days);
  return isoDay(date);
}

function instantParts(instant, timeZone) {
  const parts = new Intl.DateTimeFormat("nl-NL", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(instant);
  const pick = (type) => parts.find((p) => p.type === type)?.value ?? "";
  return {
    day: pick("day").padStart(2, "0"),
    month: pick("month").padStart(2, "0"),
    year: Number(pick("year")),
    hour: pick("hour").padStart(2, "0"),
    minute: pick("minute").padStart(2, "0"),
  };
}

function dateText(y, m, d) {
  const dd = String(d).padStart(2, "0");
  const mm = String(m).padStart(2, "0");
  return loc.date_order === "mdy" ? `${mm}/${dd}/${y}` : `${dd}-${mm}-${y}`;
}

// A clock time from 24-hour parts: "19:30", or "7:30 PM" with the 12-hour clock.
export function clockTime(hour, minute) {
  const h = Number(hour);
  const mm = String(minute).padStart(2, "0");
  if (loc.clock === "12") return `${h % 12 || 12}:${mm} ${h < 12 ? "AM" : "PM"}`;
  return `${String(h).padStart(2, "0")}:${mm}`;
}

// A typed clock time back to minutes after midnight: "19:30", "19.30", "1930", "7:30 PM",
// "7 pm" or "19"; null when it is no time. One reader for every time field, whatever the
// region's clock (#424 phase b: a native time field shows AM/PM in some browsers).
export function parseClock(text) {
  const raw = String(text ?? "").trim().toLowerCase().replace(/\s+/g, " ");
  const m = /^(\d{1,2})(?:[:.h]?(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?$/.exec(raw);
  if (!m) return null;
  let hour = Number(m[1]);
  const minute = Number(m[2] || 0);
  const half = m[3]?.[0];
  if (half) {
    if (hour < 1 || hour > 12) return null;
    hour = (hour % 12) + (half === "p" ? 12 : 0);
  }
  if (hour > 23 || minute > 59) return null;
  return hour * 60 + minute;
}

/** Minutes after midnight as the region writes a clock time ("19:30", or "7:30 PM"). */
export function clockOfMinutes(minutes) {
  return isNum(minutes) ? clockTime(Math.floor(minutes / 60) % 24, minutes % 60) : "";
}

/** A stored clock time ("19:30") as the region writes it; other text stays as it is. */
export function clockOfText(text) {
  const minutes = parseClock(text);
  return minutes === null ? String(text ?? "") : clockOfMinutes(minutes);
}

/** True with the 12-hour clock, whose times are wider ("10:30 PM"): a chart gives them room. */
export function wideClock() {
  return loc.clock === "12";
}

// "2026-09-05" -> "05-09-2026" (or "09/05/2026")
export function userDate(iso) {
  if (!iso) return "–";
  const day = String(iso).slice(0, 10);
  const [y, m, d] = day.split("-").map(Number);
  if (!y || !m || !d) return "–";
  return dateText(y, m, d);
}

export function userTime(isoTimestamp, timeZone = USER_TZ_DEFAULT) {
  if (!isoTimestamp) return "–";
  const p = instantParts(new Date(isoTimestamp), timeZone);
  return clockTime(p.hour, p.minute);
}

/** A moment as minutes after midnight on the clock of `timeZone` (#466: its place on the Day
 * view's time line); null when it is no moment. */
export function localMinutes(isoTimestamp, timeZone = USER_TZ_DEFAULT) {
  const instant = new Date(isoTimestamp || "");
  if (Number.isNaN(instant.getTime())) return null;
  const p = instantParts(instant, timeZone);
  return Number(p.hour) * 60 + Number(p.minute);
}

export function userDateTime(isoTimestamp, timeZone = USER_TZ_DEFAULT) {
  if (!isoTimestamp) return "–";
  const p = instantParts(new Date(isoTimestamp), timeZone);
  return `${dateText(p.year, p.month, p.day)} ${clockTime(p.hour, p.minute)}`;
}

// A moment with its weekday: "do 12-11-2026 19:30"; { long: true } gives "donderdag …".
export function dayDateTime(isoTimestamp, timeZone = USER_TZ_DEFAULT, { long = false } = {}) {
  if (!isoTimestamp) return "–";
  const instant = new Date(isoTimestamp);
  if (Number.isNaN(instant.getTime())) return MISSING_DAY;
  const p = instantParts(instant, timeZone);
  const iso = `${p.year}-${p.month}-${p.day}`;
  return `${long ? longDate(iso) : shortDay(iso)} ${clockTime(p.hour, p.minute)}`;
}

// "2026-09-25" -> "Friday 25-09-2026" (EN) / "vrijdag 25-09-2026" (NL)
export function longDate(iso) {
  if (!validDay(iso)) return MISSING_DAY;
  return `${weekday(iso, { long: true })} ${userDate(iso)}`;
}

export function monthName(iso, width = "long") {
  if (!validDay(iso)) return MISSING_DAY;
  return parseDay(iso).toLocaleDateString(locale(), { month: width, timeZone: "UTC" });
}

export function monthYear(iso, width = "short") {
  if (!validDay(iso)) return MISSING_DAY;
  return parseDay(iso).toLocaleDateString(locale(), { month: width, year: "numeric", timeZone: "UTC" });
}

// "2026-09-05" -> "05-09-2026"
export function shortDate(iso) {
  return userDate(iso);
}

// Weekday names, Monday first as in Python (core/user_datetime.py has the same lists).
const WEEKDAYS = {
  short: {
    en: ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
    nl: ["ma", "di", "wo", "do", "vr", "za", "zo"],
  },
  long: {
    en: ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
    nl: ["maandag", "dinsdag", "woensdag", "donderdag", "vrijdag", "zaterdag", "zondag"],
  },
};

// The first day of the week (#436): 0 = Monday, 6 = Sunday, in the same numbering as below.
export function firstWeekday() {
  return loc.week_start === "sun" ? 6 : 0;
}

// The first day of the week `iso` falls in, for a month's grid: its Monday, or its Sunday in
// the United States. `first`: another first weekday, 0 = Monday.
export function weekStartOf(iso, first = firstWeekday()) {
  const back = (parseDay(iso).getUTCDay() + 6 - first + 7) % 7;
  return addDays(iso, -back);
}

/** The Monday of the training week of `iso`: the plan's weeks, and all that is counted per
 * week, run Monday to Sunday in every region, as on the server. */
export function mondayOf(iso) {
  return weekStartOf(iso, 0);
}

// A weekday by number, 0 = Monday: "ma" / "Mon", or "maandag" / "Monday" with { long: true }.
export function weekdayName(index, { long = false } = {}) {
  const lang = language() === "nl" ? "nl" : "en";
  return WEEKDAYS[long ? "long" : "short"][lang][((index % 7) + 7) % 7];
}

// The weekday of a day alone: "do" / "Thu" (a week strip, a calendar head).
export function weekday(iso, { long = false } = {}) {
  if (!validDay(iso)) return MISSING_DAY;
  return weekdayName((parseDay(iso).getUTCDay() + 6) % 7, { long });
}

// The same short day as the server's (format_user_short_day), so a label on a page reads
// exactly like the notice and the mail: "za 21-11-2026" / "Sat 21-11-2026".
export function shortDay(iso) {
  if (!validDay(iso)) return MISSING_DAY;
  return `${weekday(iso)} ${userDate(iso)}`;
}

export function timeOfDay(isoTimestamp, timeZone = USER_TZ_DEFAULT) {
  return userTime(isoTimestamp, timeZone);
}

export function ago(isoTimestamp, now = Date.now()) {
  if (!isoTimestamp) return t("never");
  const minutes = Math.round((now - new Date(isoTimestamp).getTime()) / 60000);
  if (minutes < 1) return t("just now");
  if (minutes < 60) return t("{n} min ago", { n: minutes });
  const hours = Math.round(minutes / 60);
  if (hours < 48) return t("{n} h ago", { n: hours });
  return t("{n} days ago", { n: Math.round(hours / 24) });
}

export function sourceName(id) {
  const names = { caldav: t("iCal / CalDAV calendar"), garmin: "Garmin", withings: "Withings", strava: "Strava", files: t("Files"), garmin_export: t("Garmin export"), garmin_personal: t("Garmin backup"), strava_export: t("Strava archive"), intervals_icu: "intervals.icu", runsynergy: "RunSynergy", vibesynergy: "VibeSynergy" };
  return names[id] ?? id;
}

export function sportName(sport) {
  if (!sport) return t("Activity");
  const text = sport.replaceAll("_", " ");
  const name = text.charAt(0).toUpperCase() + text.slice(1);
  // Sport names have their own keys ("sport: Run"): "Run" alone is also a button.
  const translated = t(`sport: ${name}`);
  return translated === `sport: ${name}` ? name : translated;
}

// A diary tag as read text ("bad_sleep" -> "bad sleep").
export function tagName(tag) {
  return t(tag.replaceAll("_", " "));
}

// Escape text for HTML templates.
export function esc(text) {
  return String(text ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

// A metric's label from the catalogue, or a readable form of its id
// ("sleep.apnea_hypopnea_index" -> "Apnea hypopnea index").
const ACRONYMS = new Set(["bmi", "pwv", "hr", "hrv", "spo2", "vo2max", "ecg", "afib"]);

export function metricLabel(id, catalogue) {
  if (catalogue?.[id]?.label && catalogue[id].label !== id) return t(catalogue[id].label);
  const words = (id.split(".").slice(1).join(" ").replaceAll("_", " ") || id).split(" ");
  const text = words.map((w) => (ACRONYMS.has(w) ? w.toUpperCase() : w)).join(" ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

// "Chrome on Linux" from a browser's user-agent string; the raw string means little (#41).
export function deviceName(agent) {
  const ua = String(agent || "");
  if (!ua) return "";
  const browser = [
    [/Edg\//, "Edge"], [/OPR\/|Opera/, "Opera"], [/Firefox\//, "Firefox"], [/CriOS\//, "Chrome"],
    [/FxiOS\//, "Firefox"], [/Chrome\//, "Chrome"], [/Safari\//, "Safari"],
  ].find(([re]) => re.test(ua))?.[1];
  const system = [
    [/iPhone/, "iPhone"], [/iPad/, "iPad"], [/Android/, "Android"], [/Windows/, "Windows"],
    [/Mac OS X|Macintosh/, "macOS"], [/CrOS/, "ChromeOS"], [/Linux/, "Linux"],
  ].find(([re]) => re.test(ua))?.[1];
  if (browser && system) return t("{browser} on {system}", { browser, system });
  return browser || system || ua.slice(0, 40);
}

// A complaint's title in your language. A complaint saved without a title of its own got
// "Left calf" (the English default from body part and side); show that one translated (#40).
export function complaintTitle(item) {
  const part = String(item?.body_part || "").replaceAll("_", " ");
  const side = item?.side || "none";
  const english = side === "none" ? cap(part) : `${cap(side)} ${part}`;
  if (!part || item.title !== english) return item?.title || "";
  return cap(side === "none" ? t(part) : t("{side} {part}", { side: t(side), part: t(part) }));
}

function cap(text) {
  return text ? text[0].toUpperCase() + text.slice(1) : text;
}
