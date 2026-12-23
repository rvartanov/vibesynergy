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

export const testKey = (name) => TEST_OF.get(flat(name)) ?? CUSTOM;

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

const columnsOf = (cells) => {
  const found = {};
  cells.forEach((cell, index) => {
    const key = COLUMN_OF.get(flat(cell));
    if (key && !(key in found)) found[key] = index;
  });
  return found;
};
const isHeader = (found) => "name" in found && "value" in found;

/** Rows of cells; the delimiter is the one that gives a header, else the most cells. */
export function parseTable(text) {
  const clean = text.replace(/\r\n?/g, "\n");
  const tables = [";", ",", "\t"].map((delimiter) => split(clean, delimiter));
  const widest = (rows) => Math.max(0, ...rows.map((cells) => cells.length));
  return tables.find((rows) => rows.some((cells) => isHeader(columnsOf(cells)))) ?? tables.reduce((a, b) => (widest(b) > widest(a) ? b : a));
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

const FLAG = /^(?:[*!+\-↑↓]+|HH?|LL?|hoog|laag|high|low)$/i;

/** ``{value, unit}``, or ``{problem}``: ``inexact`` (a bound, a range or a word) or ``unreadable``. */
export function parseAmount(text) {
  const raw = String(text ?? "").trim();
  if (/^[<>≤≥]/.test(raw) || (raw && !/[\d?]/.test(raw)) || new RegExp(String.raw`^${NUMBER}\s*[-–]\s*${NUMBER}$`).test(raw)) return { problem: "inexact" };
  const match = raw.match(new RegExp(String.raw`^[*!↑↓]*\s*(${NUMBER})(?:\s+(.*)|([^\d\s?.,].*))?$`));
  const value = match ? toNumber(match[1]) : null;
  if (value === null) return { problem: "unreadable" };
  const rest = (match[2] ?? match[3] ?? "").trim();
  if (rest.includes("?")) return { problem: "unreadable" };
  return { value, unit: FLAG.test(rest) ? "" : rest };
}

/** ``[low, high]``; a bound that is not there or not clear is null. */
export function parseRange(text) {
  const raw = String(text ?? "").trim().replace(/^[([]|[)\]]$/g, "");
  const both = raw.match(new RegExp(String.raw`^(${NUMBER})\s*(?:-|–|—|tot|to|t/m)\s*(${NUMBER})(?!\d)`, "i"));
  if (both) {
    const [low, high] = [toNumber(both[1]), toNumber(both[2])];
    return low === null || high === null || low > high ? [null, null] : [low, high];
  }
  const one = raw.match(new RegExp(String.raw`^([<>≤≥])=?\s*(${NUMBER})`));
  if (!one) return [null, null];
  return "<≤".includes(one[1]) ? [null, toNumber(one[2])] : [toNumber(one[2]), null];
}

/** An ISO day, or null when the text can mean two days, is no day or lies after ``today``. */
export function parseDate(text, today) {
  const raw = String(text ?? "").trim();
  const iso = raw.match(/^(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)/);
  const other = raw.match(/^(\d{1,2})([-./])(\d{1,2})\2(\d{4})(?!\d)/);
  let parts;
  if (iso) parts = [iso[1], iso[2], iso[3]].map(Number);
  else if (other) {
    const [first, second, year] = [other[1], other[3], other[4]].map(Number);
    // With slashes both orders are in use; one number above 12 settles it.
    if (other[2] === "/" && first <= 12 && second <= 12 && first !== second) return null;
    parts = other[2] === "/" && second > 12 ? [year, first, second] : [year, second, first];
  } else return null;
  const [year, month, day] = parts;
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
    .replace(/\/l$/, "/L");

/** An item to check, from the texts a file has for one result. ``problem`` says what is open:
 * ``unreadable`` or ``unit`` can be filled in, ``inexact`` cannot be stored. */
export function toItem(raw, today) {
  const amount = parseAmount(raw.value);
  const unit = cleanUnit(raw.unit || amount.unit);
  const bound = (text) => parseAmount(text).value ?? null;
  let [low, high] = raw.low || raw.high ? [bound(raw.low), bound(raw.high)] : parseRange(raw.range);
  if (low !== null && high !== null && low > high) [low, high] = [null, null];
  const name = raw.name.replace(/\s+/g, " ").slice(0, 80);
  return {
    test: testKey(name),
    name,
    value: amount.value ?? null,
    unit,
    ref_low: low,
    ref_high: high,
    date: parseDate(raw.date, today),
    problem: amount.problem ?? (unit ? null : "unit"),
    shown: String(raw.value ?? "").trim(),
  };
}

/** ``{items}``, or ``{problem}``: ``columns`` (no test and value column) or ``empty``. */
export function readCsv(text, { today }) {
  const rows = parseTable(text);
  const at = rows.findIndex((cells) => isHeader(columnsOf(cells)));
  if (at < 0) return { problem: "columns" };
  const columns = columnsOf(rows[at]);
  const items = rows
    .slice(at + 1)
    .map((cells) => Object.fromEntries(Object.keys(COLUMNS).map((key) => [key, key in columns ? (cells[columns[key]] ?? "") : ""])))
    // A heading between the results has a name only.
    .filter((raw) => raw.name && (raw.value || raw.unit || raw.range || raw.low || raw.high))
    .map((raw) => toItem(raw, today));
  return items.length ? { items } : { problem: "empty" };
}

/** Per item whether that result is stored already (day, test, value and unit, as the server). */
export function markStored(items, stored) {
  const id = (r) => JSON.stringify([r.date, r.test, r.test === CUSTOM ? r.name.toLowerCase() : "", r.value, r.unit]);
  const known = new Set(stored.map(id));
  return items.map((item) => known.has(id(item)));
}
