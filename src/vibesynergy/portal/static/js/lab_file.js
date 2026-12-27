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
  alat: "alt alat alatgpt altgpt sgpt",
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
  range: "reference referencerange referenceinterval range refrange referentie referentiewaarde referentiewaarden normaalwaarde normaalwaarden normaal referentieinterval referentiewaardes refwaarde refwaarden",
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
    // Two columns with results: the file does not say here which one is meant.
    else if (key === "value") found.twice = true;
    // Beside a column that says "test", one that only says "name" can be a person's.
    else if (key === "name" && PLAIN_NAME.has(flat(cells[found.name]))) found.name = index;
  });
  return found;
};
const isHeader = (found) => "name" in found && "value" in found && !found.twice;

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

const FLAG = /^(?:[*!↑↓]+|HH?|LL?|A|N|hoog|laag|high|low|normaal|normal|abnormaal|abnormal)$/i;
const MAX_UNIT = 30; // what the store takes

// What can be a unit: it starts as one (mmol, %, /L, 10^9), never as a second number.
// Nor does a number follow in it, but for "x 10^9": that would be the next column.
// "10 /L" lost its power.
const isUnit = (text) => text.length <= MAX_UNIT && !/(?:^|[x×*\s])10\s*\//.test(text) && !FLAG.test(text.split(" ")[0]) && !/\s\d/.test(text.replace(/^[x×]\s+(?=10)/, "x")) && /^(?:10(?=[\^*eE⁰¹²³⁴-⁹])|\/(?=\p{L})|(?!E[+-]?\d)[\p{L}%‰µ°×])/iu.test(text);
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
 * ``unreadable``, ``unit`` or ``name`` can be filled in, ``inexact`` cannot be stored. ``unclear`` is a
 * reference the file gives but that could not be read. */
export function toItem(raw, today, options) {
  const amount = parseAmount(raw.value);
  const written = raw.unit || amount.unit || "";
  const unit = isUnit(written) && !raw.unsure ? cleanUnit(written) : "";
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
    problem: problem ?? (unit ? (raw.guessed ? "name" : null) : "unit"),
    // The name is to be checked as well, also when something else is open first.
    guessed: Boolean(raw.guessed),
    shown: String(raw.value ?? "").trim(),
  };
}

// A heading between the results has a name only.
const isResult = (raw) => raw.name && (raw.value || raw.unit || raw.range || raw.low || raw.high);

// Another sample than blood: sodium in urine is not the listed sodium. It can stand in the row
// or in a heading over it, and then the athlete checks the name.
const OTHER_SAMPLE = /(?<!p)urin|liquor|faeces|feces|ontlasting|stool|speeksel|saliva|sputum/i;
// What a heading over another sample can say besides the sample: "Urine portie (24 uur)".
const SAMPLE_WORDS = /(?:portie|ochtend|onderzoek|sediment|materiaal|material|monster|sample|specimen|soort|type|uurs?|hours?|random|spot|van|of|in)/gi;
const isOnlySample = (name) => !/\p{L}{2}/u.test(name.replace(new RegExp(`\\p{L}*(?:${OTHER_SAMPLE.source})\\p{L}*`, "giu"), "").replace(SAMPLE_WORDS, ""));
// Only a line that is nothing but the word blood, or a field that is always of blood, ends the
// other sample: "Chemistry" can stand under "Urine" too.
const OF_BLOOD = /^(?:ha?ematolog|bloedbeeld|(?:full)?bloodcount|lipid|vetten|vitamin|hormon|schildklier|thyroid|ijzerstatus)/;
const isBlood = (text) => /^(?:(?:materiaal|material|monster|sample|specimen)(?:soort|type)?[:\s]*)?(?:bloed|blood|serum|plasma)(?:onderzoek)?$/i.test(text.trim()) || (HEADINGS.has(flat(text)) && OF_BLOOD.test(flat(text)));
function sampleWatch() {
  let under = false;
  const line = (text) => {
    if (OTHER_SAMPLE.test(text)) under = true;
    else if (isBlood(text)) under = false;
  };
  const row = (raw, cells) => {
    const text = cells.join(" ");
    const other = OTHER_SAMPLE.test(text);
    // "Material | Urine", "Urine | 24 hours", or a heading as wide as two columns.
    const heading = other && (isOnlySample(raw.name) || (raw.value.startsWith("? ") && !/\d/.test(raw.value)));
    if (heading || !isResult(raw)) line(text);
    if (heading || ((under || other) && !OTHER_SAMPLE.test(raw.name))) raw.guessed = true;
    return raw;
  };
  // Above the results a letter can mention anything; a short text, or one that names the
  // material, says what the sample is.
  const above = (cells) => cells.filter((text) => text.length <= 40 || /materia|monster|sample|specimen/i.test(text)).forEach(line);
  return { line, row, above };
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
  const watch = sampleWatch();
  for (const cells of rows.slice(0, at)) watch.above(cells);
  const raws = rows
    .slice(at + 1)
    .map((cells) => {
      const raw = { ...EMPTY, ...Object.fromEntries(Object.entries(columns).map(([key, index]) => [key, cells[index] ?? ""])) };
      // The row's own text is shown, for the athlete to fill in.
      return isSplit(cells) ? { ...EMPTY, name: raw.name, value: `? ${cells.filter((c) => c && c !== raw.name).join(", ")}` } : watch.row(raw, cells);
    })
    .filter(isResult);
  return toItems(raws, today);
}

// The items of all results in a file, with one date for all when it names at most one
// (``apart``: it names more, outside the results).
function toItems(raws, today, apart = false) {
  if (!raws.length) return { problem: "empty" };
  const monthFirst = raws.some((raw) => /^\d{1,2}-(?:1[3-9]|[23]\d)-\d{4}/.test(raw.date));
  const items = raws.map((raw) => toItem(raw, today, { monthFirst }));
  const days = new Set(raws.map((raw, i) => items[i].date ?? raw.date).filter(Boolean));
  const shared = !apart && days.size < 2;
  const day = items.find((item) => item.date)?.date ?? null;
  return { items: shared ? items.map((item) => ({ ...item, date: day })) : items, shared };
}

// A word off the line of its cell, or smaller: a footnote, a power or an index.
const isOff = (word, first) => Math.abs(word.y - first.y) > first.size * 0.08 || Math.abs(word.size - first.size) > first.size * 0.1;
const isRaised = (word, first) => isOff(word, first) && word.y > first.y;

// Puts a word behind the text of its cell. What is off the line never joins a number: it can
// be a footnote. Behind a name or unit a raised word is one too (``marked``: the athlete
// checks), but for 10⁹ and the m² of an eGFR; a lowered one belongs to it (HbA₁c).
function extend(cell, word, text, size, gap) {
  if (isOff(word, cell.first)) {
    const raised = isRaised(word, cell.first);
    if (/10$/.test(cell.text) && raised) cell.text += `^${text}`;
    else if (FLAG.test(text)) {
      // Behind a value a flag is known; behind a name or unit it could be part of it.
      if (/^[<>≤≥]?\s*[\d.,]+$/.test(cell.text)) cell.text += ` ${text}`;
      else cell.marked = true;
    } else if (/\d$/.test(cell.text)) cell.text += ` (${text})`;
    else if (raised && !(/1[.,]73 ?m$/.test(cell.text) && text === "2")) cell.marked = true;
    else cell.text += (gap > size * 0.12 ? " " : "") + text;
    return;
  }
  // Words over each other are not one word either.
  cell.text += (gap > size * 0.12 || gap < size * -0.2 || /^\s/.test(word.text) || cell.open ? " " : "") + text;
}

// The words of a page as lines of cells, top to bottom. A word is ``{text, x, width, y, size}``
// (``y`` runs up, as in a PDF); a gap wider than a space starts a new cell.
function linesOf(words) {
  const lines = [];
  const sorted = words.filter((w) => w.text.trim() && w.size > 0).sort((a, b) => b.size - a.size);
  for (const word of sorted) {
    const line = lines.find((l) => Math.abs(l.y - word.y) < l.size * 0.45);
    if (line) line.words.push(word);
    else lines.push({ y: word.y, size: word.size, words: [word] });
  }
  return lines
    .sort((a, b) => b.y - a.y)
    .map(({ y, size, words: found }) => {
      const cells = [];
      for (const word of found.sort((a, b) => a.x - b.x)) {
        const cell = cells.at(-1);
        // Bold drawn by printing the word twice.
        if (cell && cell.last.text === word.text && Math.abs(cell.last.x - word.x) < size * 0.2) continue;
        const gap = cell ? word.x - cell.end : Infinity;
        const text = word.text.trim();
        if (gap > size * 0.6) cells.push({ text, x: word.x, end: word.x + word.width, first: word });
        else {
          extend(cell, word, text, size, gap);
          cell.end = Math.max(cell.end, word.x + word.width);
        }
        cells.at(-1).last = word;
        cells.at(-1).open = /\s$/.test(word.text);
      }
      return { y, size, cells };
    });
}

// The columns under a header line. A column this reader does not know (a remark, the previous
// result) keeps its place, so its text goes nowhere else.
function pdfColumns(cells) {
  const found = columnsOf(cells.map((c) => c.text));
  if (!("value" in found) || found.twice || cells.filter((c) => COLUMN_OF.get(flat(c.text)) === "name" && !PLAIN_NAME.has(flat(c.text))).length > 1) return null;
  const columns = cells.map((c, i) => ({ x: c.x, end: c.end, key: Object.keys(found).find((key) => found[key] === i) ?? null }));
  // The names can stand under no header of their own, left of the rest.
  if (!("name" in found)) {
    if (columns[0].key === null || !("unit" in found || "range" in found)) return null;
    columns.unshift({ x: -Infinity, end: -Infinity, key: "name" });
  }
  return columns;
}

// The texts of one line by column; ``null`` when a cell lies under two columns.
function pdfRow(cells, columns) {
  const raw = { ...EMPTY };
  for (const cell of cells) {
    const under = columns.filter((c) => cell.x < c.end && cell.end > c.x);
    if (under.length > 1) return null;
    const next = columns.findIndex((c) => c.x >= cell.end);
    // A flag has often no header of its own, and a number can stand right of its header.
    if (!under.length && FLAG.test(cell.text)) continue;
    if (!under.length && next > 0 && columns[next].key === "unit" && columns[next - 1].key === "value" && /^[<>≤≥\d]/.test(cell.text)) under.push(columns[next - 1]);
    const gap = (c) => Math.max(c.x - cell.end, cell.x - c.end);
    const column = under[0] ?? (columns[0].x === -Infinity && cell.end <= columns[1].x && cell === cells[0] ? columns[0] : columns.reduce((a, b) => (gap(b) < gap(a) ? b : a)));
    if (column.key) raw[column.key] = `${raw[column.key]} ${cell.text}`.trim();
    if (cell.marked && column.key === "name") raw.guessed = true;
    if (cell.marked && column.key === "unit") raw.unsure = true;
  }
  return raw;
}

// The day the sample was taken, only right behind its label: a report also names a day of
// birth and of printing.
const TAKEN = /(?:(?:datum )?monster(?:name|afname|datum)|afname(?: ?datum)?|datum (?:van )?afname|afgenomen(?: op)?|collect(?:ed|ion)(?: date| on)?|(?:specimen|sample) date|date (?:of )?collect(?:ed|ion))\s*:?\s*(\d{1,4}[-./]\d{1,2}[-./]\d{1,4})/i;
function takenOn(text) {
  if (/vorig|eerder|laatst|volgend|previous|prior|earlier|\blast\b|\bnext\b/i.test(text)) return undefined;
  const [label, day] = text.match(TAKEN) ?? [];
  // English writes the month first as often: 02-01-2030 then means two days.
  return day && /collect|specimen|sample/i.test(label) ? day.replace(/^(\d{1,2})-(\d{1,2})-/, "$1/$2/") : day;
}

// A line with column names, or dates for columns, that is no header this reader can use: what
// follows is another table. "Name … Date …" alone is the line about the person.
const isAboutPerson = (cells) => cells.some((c) => /geboorte|birth|rapportdatum|report date|afgedrukt|printed/i.test(c.text));
const isOtherTable = (cells, inTable) => {
  // "Normaal" is a column name and a result.
  const keys = cells.map((c) => (/^normaal$/i.test(c.text) ? null : COLUMN_OF.get(flat(c.text)))).filter(Boolean);
  const days = cells.filter((c) => /^\d{1,2}[-./]\d{1,2}[-./]\d{4}$/.test(c.text)).length;
  return (keys.length > 1 && keys.some((key) => key !== "name" && key !== "date")) || (days > 1 && (inTable || keys.some((key) => key !== "date")));
};

// Lines that are no result: a heading over some results, and what a page says of the person.
const HEADINGS = new Set(
  "hematologie haematologie hematology haematology chemie klinischechemie chemistry clinicalchemistry nierfunctie renalfunction kidneyfunction leverfunctie liverfunction schildklier schildklierfunctie thyroid thyroidfunction lipiden lipids vetten vitamines vitaminen vitamins hormonen hormones elektrolyten electrolytes endocrinologie endocrinology immunologie immunology bloedbeeld bloodcount fullbloodcount algemeen overig overige general other nieren lever kidneys liver ijzerstatus eiwitten proteins enzymen enzymes".split(" "),
);
const HEADING = /(?:profiel|profile|panel|functie|function|function tests|blood count|onderzoek|algemeen|overige?|general|other|einde rapport|end of report|bloedbeeld|chemie|chemistry|status|nieren|lever|kidneys?|liver)$/i;
const isHeading = (name) => HEADINGS.has(flat(name)) || (/^\p{Lu}/u.test(name) && (HEADING.test(name) || /^(?:bloedbeeld|opmerking|remark|comment)/i.test(name)));
const PERSON = new Set("leeftijd age geslacht sex gender lengte height gewicht weight pagina page bladzijde patient patientnummer".split(" "));

// The rows of a table with the names that run over two lines put together. A name with a
// loose line right above or below it can be longer than it looks, so the athlete checks it.
function wholeNames(rows) {
  const near = (a, b) => a && b && Math.abs(a.y - b.y) < a.size * 1.7;
  // Before a line that goes on in small letters only a known heading is one.
  const isName = (row, goes) => row && !row.used && row.raw.name && !isResult(row.raw) && !(goes ? HEADINGS.has(flat(row.raw.name)) : isHeading(row.raw.name));
  const goesOn = (name) => /^[(\p{Ll}]/u.test(name);
  rows.forEach((row, i) => {
    const { raw } = row;
    if (row.used || !isResult({ ...raw, name: "?" })) return;
    const [above, below] = [rows[i - 1], rows[i + 1]];
    // A second reference below the first (women, men): nobody knows which one holds.
    if (near(row, below) && raw.range && below.raw.range && !below.raw.name && !below.raw.value) {
      below.used = true;
      raw.range += ` / ${below.raw.range}`;
    }
    const join = (other, name) => {
      other.used = true;
      raw.name = name.trim();
    };
    const goes = !raw.name || goesOn(raw.name);
    if (near(row, above) && isName(above, goes)) {
      raw.guessed = true;
      if (goes) join(above, `${above.raw.name} ${raw.name}`);
    }
    if (near(row, below) && isName(below)) {
      raw.guessed = true;
      if (row.nameless || goesOn(below.raw.name)) join(below, `${raw.name} ${below.raw.name}`);
    }
    if (!raw.name) Object.assign(raw, { name: "?", guessed: true });
  });
  return rows.filter((row) => !row.used).map((row) => row.raw).filter((raw) => isResult(raw) && !PERSON.has(flat(raw.name)));
}

/** The results in the words of a PDF, page by page: as ``readCsv``, with ``partial`` when the
 * file holds a table that was not read. The problem ``scan``: there are no words in it. */
export function readPages(pages, { today }) {
  const lines = pages.map(linesOf);
  if (!lines.some((page) => page.length)) return { problem: "scan" };
  const tables = [];
  const days = new Set();
  const watch = sampleWatch();
  let columns = null;
  let seen = false;
  let partial = false;
  for (const page of lines) {
    const rows = [];
    const here = new Set();
    // Above its own header a page has no results; without one the table goes on.
    if (page.some(({ cells }) => pdfColumns(cells))) columns = null;
    for (const { y, size, cells } of page) {
      const texts = cells.map((c) => c.text);
      const day = takenOn(texts.join(" "));
      const header = pdfColumns(cells);
      if (header) {
        columns = header;
        seen = true;
      } else if (day) {
        days.add(day);
        here.add(day);
        watch.line(texts.join(" "));
      } else if (columns && isAboutPerson(cells)) {
        continue;
      } else if (isOtherTable(cells, columns)) {
        columns = null;
        partial = true;
      } else if (columns) {
        const raw = pdfRow(cells, columns) ?? { ...EMPTY, name: texts[0], value: `? ${texts.slice(1).join(" ")}` };
        rows.push({ y, size, raw: watch.row(raw, texts), nameless: !raw.name });
      } else watch.above(texts);
    }
    tables.push({ raws: wholeNames(rows), here });
  }
  if (!seen) return { problem: "columns" };
  return fromTables(tables, days, today, partial);
}

/** The results the AI copied from the pictures of a report, page by page: ``{date, results}``
 * with only texts (``lab_reader.clean``). The same rules decide what they mean. */
export function readCopied(pages, { today }) {
  const days = new Set();
  const tables = pages.map(({ date, results }) => {
    const watch = sampleWatch();
    if (date) days.add(date);
    // Nothing legible is a result to fill in, not one to leave out.
    // Results have a date of their own when the page has a column per date. One without is then
    // of a column whose date could not be read, and no other date holds for it.
    const columns = results.some((raw) => raw.date);
    const raws = results.map(({ sample, ...raw }) =>
      watch.row({ ...EMPTY, ...raw, name: raw.name || "?", value: raw.value || "?", guessed: !raw.name, undated: columns && !raw.date }, [raw.name, sample]),
    );
    return { raws, here: new Set(date ? [date] : []) };
  });
  return fromTables(tables, days, today, false);
}

// The items of tables that each can name the day of the sample (``here``).
function fromTables(tables, days, today, partial) {
  // One day in the whole file is the day of all results; with more, only that of its own page.
  const apart = days.size > 1;
  const raws = tables.flatMap(({ raws: found, here }) => {
    const from = apart ? here : days;
    const day = from.size === 1 ? [...from][0] : "";
    return found.map((raw) => ({ ...raw, date: raw.date || (raw.undated ? "" : day) }));
  });
  const found = toItems(raws, today, apart || raws.some((raw) => raw.undated));
  return found.problem ? found : { ...found, partial };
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
