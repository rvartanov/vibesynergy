// Lab results out of a file (#219, docs/design/lab-results.md), read in the browser: the file
// itself is never uploaded or kept. This module only turns text into items the athlete checks.
// It never guesses: what can mean two things is left open for the athlete to fill in.

const CUSTOM = "custom";

// Lab names of the listed tests, Dutch and English, compared without case, accents,
// spaces and punctuation. A name with more in it (", urine") is another test and stays its own.
const NAMES = {
  hemoglobin: "hemoglobin haemoglobin hemoglobine hb hgb",
  hematocrit: "hematocrit haematocrit hematocriet ht hct",
  leukocytes: "leukocytes leucocytes leukocyten leucocyten wittebloedcellen whitebloodcells wbc",
  ferritin: "ferritin ferritine",
  vitamin_d: "vitamind vitamined 25ohvitamined 25ohvitamind 25hydroxyvitamind 25hydroxyvitamined vitamind25oh vitamined25oh",
  vitamin_b12: "vitaminb12 vitamineb12 cobalamin cobalamine",
  folate: "folate foliumzuur folicacid folaat",
  glucose_fasting: "fastingglucose glucosefasting glucosenuchter nuchtereglucose nuchterglucose",
  hba1c: "hba1c hba1cifcc",
  cholesterol_total: "totalcholesterol cholesteroltotal totaalcholesterol cholesteroltotaal cholesterol",
  cholesterol_hdl: "hdlcholesterol cholesterolhdl hdl",
  cholesterol_ldl: "ldlcholesterol cholesterolldl ldl",
  triglycerides: "triglycerides triglyceriden",
  creatinine: "creatinine kreatinine",
  egfr: "egfr egfrckdepi ckdepi",
  sodium: "sodium natrium",
  potassium: "potassium kalium",
  magnesium: "magnesium",
  alat: "alt alat alatgpt altgpt sgpt gpt",
  creatine_kinase: "creatinekinase creatinekinaseck ck cpk",
  crp: "crp creactiveprotein creactiefproteine creactiefproteinecrp",
  tsh: "tsh",
  testosterone: "testosterone testosteron",
};
const TEST_OF = new Map(Object.entries(NAMES).flatMap(([key, names]) => names.split(" ").map((name) => [name, key])));

const COLUMNS = {
  name: "test testname testnaam naam name bepaling onderzoek analyse analyte component parameter omschrijving",
  value: "value waarde uitslag result resultaat testresult",
  unit: "unit units eenheid eenheden",
  range: "reference referencerange referenceinterval range refrange referentie referentiewaarde referentiewaarden normaalwaarde normaalwaarden normaal",
  low: "reflow referencelow lowerlimit ondergrens referentieondergrens refmin",
  high: "refhigh referencehigh upperlimit bovengrens referentiebovengrens refmax",
  date: "date datum afnamedatum datumafname datumvanafname collectiondate collected testdate",
};
const COLUMN_OF = new Map(Object.entries(COLUMNS).flatMap(([key, names]) => names.split(" ").map((name) => [name, key])));

const flat = (text) =>
  String(text ?? "")
    .normalize("NFKD")
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]/gu, "");

// "Cholesterol/HDL" is a ratio and "HDL %" a share, not HDL cholesterol.
export const testKey = (name) => (/[/:%]/.test(name) ? CUSTOM : (TEST_OF.get(flat(name)) ?? CUSTOM));

/** The text of a file's bytes: UTF-8, UTF-16 with its mark, else the older Windows encoding. */
export function decodeText(bytes) {
  if (bytes[0] === 0xff && bytes[1] === 0xfe) return new TextDecoder("utf-16le").decode(bytes);
  try {
    return new TextDecoder("utf-8", { fatal: true }).decode(bytes);
  } catch {
    return new TextDecoder("windows-1252").decode(bytes);
  }
}

function split(text, delimiter) {
  const rows = [];
  let row = [];
  let cell = "";
  let quoted = false;
  for (let i = 0; i < text.length; i += 1) {
    const c = text[i];
    if (quoted) {
      if (c !== '"') cell += c;
      else if (text[i + 1] === '"') {
        cell += '"';
        i += 1;
      } else quoted = false;
    } else if (c === '"' && !cell.trim()) {
      cell = "";
      quoted = true;
    } else if (c === delimiter) {
      row.push(cell.trim());
      cell = "";
    } else if (c === "\n") {
      row.push(cell.trim());
      rows.push(row);
      row = [];
      cell = "";
    } else cell += c;
  }
  row.push(cell.trim());
  rows.push(row);
  return rows.filter((cells) => cells.some(Boolean));
}

const PLAIN_NAME = new Set(["name", "naam"]);

const columnsOf = (cells) => {
  const found = {};
  cells.forEach((cell, index) => {
    const key = COLUMN_OF.get(flat(cell));
    if (key && !(key in found)) found[key] = index;
    // Beside a column that says "test", one that only says "name" can be a person's.
    else if (key === "name" && PLAIN_NAME.has(flat(cells[found.name]))) found.name = index;
  });
  return found;
};
const isHeader = (found) => "name" in found && "value" in found;

/** Rows of cells; the delimiter is the one that gives a header, else the most cells. */
export const parseTable = (text) => tableOf(text).rows;

function tableOf(text) {
  const clean = text.replace(/\r\n?/g, "\n");
  const tables = [";", ",", "\t"].map((delimiter) => ({ delimiter, rows: split(clean, delimiter) }));
  const widest = ({ rows }) => Math.max(0, ...rows.map((cells) => cells.length));
  return tables.find(({ rows }) => rows.some((cells) => isHeader(columnsOf(cells)))) ?? tables.reduce((a, b) => (widest(b) > widest(a) ? b : a));
}

const NUMBER = String.raw`-?\d+(?:[.,]\d+)*`;

// A number, or null when the text can mean two numbers (1.234: thousands or decimals).
function toNumber(text) {
  const signs = text.match(/[.,]/g) ?? [];
  if (!signs.length) return Number(text);
  const last = signs.at(-1);
  if (new Set(signs).size === 2) {
    const other = last === "," ? "." : ",";
    const grouped = new RegExp(String.raw`^-?\d{1,3}(?:[${other}]\d{3})+[${last}]\d+$`);
    return grouped.test(text) ? Number(text.replaceAll(other, "").replace(last, ".")) : null;
  }
  if (signs.length > 1 || /^-?[1-9]\d{0,2}[.,]\d{3}$/.test(text)) return null;
  return Number(text.replace(",", "."));
}

const FLAG = /^(?:[*!↑↓]+|HH?|LL?|hoog|laag|high|low)$/i;
const MAX_UNIT = 30; // what the store takes

// What can be a unit: it starts as one (mmol, %, /L, 10^9), never as a second number.
const isUnit = (text) => text.length <= MAX_UNIT && /^(?:10(?=[\^*eE⁰¹²³⁴-⁹])|\/(?=\p{L})|(?!E[+-]?\d)[\p{L}%‰µ°×])/iu.test(text);
// The same behind a number, where a remark can stand too: one word.
const isUnitWord = (text) => isUnit(text) && !/\s/.test(text.replace(/^[x×]\s+(?=10)/, "x"));

/** ``{value, unit}``, or ``{problem}``: ``inexact`` (a bound, a range or a word) or
 * ``unreadable``: anything behind the number that is no unit or flag, too. */
export function parseAmount(text) {
  const raw = String(text ?? "").trim();
  if (/^[<>≤≥]/.test(raw) || (raw && !/[\d?]/.test(raw)) || new RegExp(String.raw`^${NUMBER}\s*[-–]\s*${NUMBER}$`).test(raw)) return { problem: "inexact" };
  const match = raw.match(new RegExp(String.raw`^[*!↑↓]*\s*(${NUMBER})(?:\s+(.*)|([^\d\s.,].*))?$`));
  const value = match ? toNumber(match[1]) : null;
  const rest = (match?.[2] ?? match?.[3] ?? "").replace(/(\S)[*!↑↓]+$/, "$1").trim();
  if (value === null || !(rest === "" || FLAG.test(rest) || isUnitWord(rest))) return { problem: "unreadable" };
  return { value, unit: FLAG.test(rest) ? "" : rest };
}

/** ``[low, high]``; a bound that is not there or not clear is null, as is a range in another
 * unit than the result (``unit``). */
export function parseRange(text, unit = "") {
  const raw = String(text ?? "").trim().replace(/^[([]|[)\]]$/g, "");
  const known = (rest) => rest === "" || sameUnit(rest, unit);
  const both = raw.match(new RegExp(String.raw`^(${NUMBER})\s*(?:-|–|—|tot|to|t/m)\s*(${NUMBER})(?!\d)\s*(.*)$`, "i"));
  if (both) {
    const [low, high] = [toNumber(both[1]), toNumber(both[2])];
    return low === null || high === null || low > high || !known(both[3]) ? [null, null] : [low, high];
  }
  const one = raw.match(new RegExp(String.raw`^([<>≤≥])=?\s*(${NUMBER})(?!\d)\s*(.*)$`));
  if (!one || !known(one[3])) return [null, null];
  return "<≤".includes(one[1]) ? [null, toNumber(one[2])] : [toNumber(one[2]), null];
}

/** An ISO day, or null when the text can mean two days, is no day or lies after ``today``.
 * ``monthFirst``: the file has dashed dates in that order too, so dashes settle nothing. */
export function parseDate(text, today, { monthFirst = false } = {}) {
  const raw = String(text ?? "").trim();
  const iso = raw.match(/^(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)/);
  const other = raw.match(/^(\d{1,2})([-./])(\d{1,2})\2(\d{4})(?!\d)/);
  let parts;
  if (iso) parts = [iso[1], iso[2], iso[3]].map(Number);
  else if (other) {
    const [first, second, year] = [other[1], other[3], other[4]].map(Number);
    // With slashes both orders are in use; one number above 12 settles it.
    const either = other[2] === "/" || monthFirst;
    if (either && first <= 12 && second <= 12 && first !== second) return null;
    parts = either && second > 12 ? [year, first, second] : [year, second, first];
  } else return null;
  const [year, month, day] = parts;
  if (year < 1900) return null;
  const date = new Date(Date.UTC(year, month - 1, day));
  if (date.getUTCMonth() !== month - 1 || date.getUTCDate() !== day) return null;
  const out = date.toISOString().slice(0, 10);
  return out > today ? null : out;
}

/** One way to write a unit, so the same result is recognised again: µ as one sign, /L. */
export const cleanUnit = (text) =>
  String(text ?? "")
    .trim()
    .replace(/\s+/g, " ")
    .replaceAll("\u03bc", "\u00b5")
    .replace(/^u(?=(?:g|mol)\b)/, "\u00b5")
    .replace(/(^|\/)l(?=\/|$)/g, "$1L");

const sameUnit = (a, b) => cleanUnit(a).toLowerCase() === cleanUnit(b).toLowerCase();

/** An item to check, from the texts a file has for one result. ``problem`` says what is open:
 * ``unreadable`` or ``unit`` can be filled in, ``inexact`` cannot be stored. ``unclear`` is a
 * reference the file gives but that could not be read. */
export function toItem(raw, today, options) {
  const amount = parseAmount(raw.value);
  const written = raw.unit || amount.unit || "";
  const unit = isUnit(written) ? cleanUnit(written) : "";
  let { problem = null } = amount;
  // A unit cell with a number in it is another column; two different units contradict.
  const shifted = /^\d/.test(written) && !isUnit(written);
  if (!problem && (shifted || (raw.unit && amount.unit && !sameUnit(raw.unit, amount.unit)))) problem = "unreadable";
  const bound = (text) => {
    const found = parseAmount(text);
    return found.unit && unit && !sameUnit(found.unit, unit) ? null : (found.value ?? null);
  };
  let [low, high] = raw.low || raw.high ? [bound(raw.low), bound(raw.high)] : parseRange(raw.range, unit);
  if (low !== null && high !== null && low > high) [low, high] = [null, null];
  const reference = (raw.low || raw.high ? `${raw.low} – ${raw.high}` : raw.range).trim();
  const partly = (raw.low && low === null) || (raw.high && high === null);
  if (partly) [low, high] = [null, null];
  const name = raw.name.replace(/\s+/g, " ").slice(0, 80);
  return {
    test: testKey(name),
    name,
    value: problem ? null : amount.value,
    unit,
    ref_low: low,
    ref_high: high,
    unclear: reference && low === null && high === null ? reference : null,
    date: parseDate(raw.date, today, options),
    problem: problem ?? (unit ? null : "unit"),
    shown: String(raw.value ?? "").trim(),
  };
}

const EMPTY = Object.fromEntries(Object.keys(COLUMNS).map((key) => [key, ""]));

/** ``{items, shared}``, or ``{problem}``: ``columns`` (no test and value column) or ``empty``.
 * ``shared`` when the file names at most one day, readable or not: one date for all. */
export function readCsv(text, { today }) {
  const { rows, delimiter } = tableOf(text);
  const at = rows.findIndex((cells) => isHeader(columnsOf(cells)));
  if (at < 0) return { problem: "columns" };
  const columns = columnsOf(rows[at]);
  const width = rows[at].length;
  const used = new Set([columns.low, columns.high]);
  // In a file with commas a decimal comma can split a value, and then nothing is where the
  // header says: the row is longer than the header, or a bare number follows the value.
  const isSplit = (cells) => delimiter === "," && (cells.length > width || (/^\d+$/.test(cells[columns.value + 1] ?? "") && !used.has(columns.value + 1)));
  const raws = rows
    .slice(at + 1)
    .map((cells) => {
      const raw = { ...EMPTY, ...Object.fromEntries(Object.entries(columns).map(([key, index]) => [key, cells[index] ?? ""])) };
      // The row's own text is shown, for the athlete to fill in.
      return isSplit(cells) ? { ...EMPTY, name: raw.name, value: `? ${cells.filter((c) => c && c !== raw.name).join(", ")}` } : raw;
    })
    // A heading between the results has a name only.
    .filter((raw) => raw.name && (raw.value || raw.unit || raw.range || raw.low || raw.high));
  if (!raws.length) return { problem: "empty" };
  const monthFirst = raws.some((raw) => /^\d{1,2}-(?:1[3-9]|[23]\d)-\d{4}/.test(raw.date));
  const items = raws.map((raw) => toItem(raw, today, { monthFirst }));
  const days = new Set(raws.map((raw, i) => items[i].date ?? raw.date).filter(Boolean));
  const shared = days.size < 2;
  const day = items.find((item) => item.date)?.date ?? null;
  return { items: shared ? items.map((item) => ({ ...item, date: day })) : items, shared };
}

/** Per item whether that result is stored already (day, test, value and unit, as the
 * server), or stands higher up in the file. */
export function markStored(items, stored) {
  const id = (r) => JSON.stringify([r.date, r.test, r.test === CUSTOM ? r.name.toLowerCase() : "", r.value, cleanUnit(r.unit)]);
  const known = new Set(stored.map(id));
  return items.map((item) => {
    const there = known.has(id(item));
    if (!item.problem) known.add(id(item));
    return there;
  });
}
