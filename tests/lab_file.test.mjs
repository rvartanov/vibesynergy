// Lab results from a file (#219): what is read from a CSV on the device. Made-up values only.
import test from "node:test";
import assert from "node:assert/strict";
import { decodeText, markStored, parseAmount, parseDate, parseRange, parseTable, readCopied, readCsv, readPages } from "../src/vibesynergy/portal/static/js/lab_file.js";

const TODAY = "2030-03-04";
const read = (text) => readCsv(text, { today: TODAY });

test("a table splits on its own delimiter and keeps quoted cells whole", () => {
  assert.deepEqual(parseTable('a;b\r\n"x;1";"say ""hi"""\r\n'), [["a", "b"], ["x;1", 'say "hi"']]);
  assert.deepEqual(parseTable('a,b\n"1,5",2'), [["a", "b"], ["1,5", "2"]]);
  assert.deepEqual(parseTable("a\tb\n1\t2"), [["a", "b"], ["1", "2"]]);
});

test("text in the older Windows encoding keeps its µ", () => {
  assert.equal(decodeText(new Uint8Array([0xb5, 0x67])), "µg");
  assert.equal(decodeText(new TextEncoder().encode("\ufeffµg")), "µg");
  assert.equal(decodeText(new Uint8Array([0xff, 0xfe, 0xb5, 0x00, 0x67, 0x00])), "µg");
});

test("an amount is an exact number, or says why not", () => {
  assert.deepEqual(parseAmount("50"), { value: 50, unit: "" });
  assert.deepEqual(parseAmount("1,5 mmol/L"), { value: 1.5, unit: "mmol/L" });
  assert.deepEqual(parseAmount("0,123"), { value: 0.123, unit: "" });
  assert.deepEqual(parseAmount("1.234,5"), { value: 1234.5, unit: "" });
  assert.deepEqual(parseAmount("50 H"), { value: 50, unit: "" });
  assert.deepEqual(parseAmount("* 50 ↑"), { value: 50, unit: "" });
  // Thousands or decimals: the file does not say, so nobody guesses.
  assert.equal(parseAmount("1.234").problem, "unreadable");
  assert.equal(parseAmount("5?").problem, "unreadable");
  assert.equal(parseAmount("").problem, "unreadable");
  // Whatever stands behind the number and is no unit or flag is not thrown away.
  for (const text of ["1 234", "1\u00a0234,5", "1.5E3", "4.5E9", "1:80", "120/80", "8.5 (was 9.1)", "3.5 - 5.0 mmol/L", "90+", "4.5E+09", "2.5e11", "5.2 see the remark"]) {
    assert.equal(parseAmount(text).problem, "unreadable", text);
  }
  assert.deepEqual(parseAmount("5 mmol/L*"), { value: 5, unit: "mmol/L" });
  assert.deepEqual(parseAmount("4,5 ×10^9/L"), { value: 4.5, unit: "×10^9/L" });
  assert.deepEqual(parseAmount("4,5 x 10^9/L"), { value: 4.5, unit: "x 10^9/L" });
  for (const text of ["< 5", ">90", "≤ 3", "negatief", "5-10"]) assert.equal(parseAmount(text).problem, "inexact", text);
});

test("a reference range in the ways labs write it", () => {
  assert.deepEqual(parseRange("20 - 200"), [20, 200]);
  assert.deepEqual(parseRange("(3,5–5,5)"), [3.5, 5.5]);
  assert.deepEqual(parseRange("20 tot 200 µg/L", "ug/l"), [20, 200]);
  assert.deepEqual(parseRange("< 200"), [null, 200]);
  assert.deepEqual(parseRange(">= 20"), [20, null]);
  for (const text of ["", "200 - 20", "1.234 - 5", "zie opmerking", "<0,5 of >2", "3.5-5.0E3", "3-5-7", "1 000 - 2 000", "18-65 jaar", "70 - 100 mg/dL"]) assert.deepEqual(parseRange(text), [null, null], text);
});

test("a date counts only when it can mean one day, not in the future", () => {
  assert.equal(parseDate("2030-02-01", TODAY), "2030-02-01");
  assert.equal(parseDate("2030-02-01T08:15:00", TODAY), "2030-02-01");
  assert.equal(parseDate("01-02-2030 08:15", TODAY), "2030-02-01");
  assert.equal(parseDate("1.2.2030", TODAY), "2030-02-01");
  assert.equal(parseDate("25/02/2030", TODAY), "2030-02-25");
  assert.equal(parseDate("02/25/2030", TODAY), "2030-02-25");
  assert.equal(parseDate("02/02/2030", TODAY), "2030-02-02");
  for (const text of ["01/02/2030", "31-02-2030", "05-03-2030", "1-2-30", "0001-01-01", "", "x"]) assert.equal(parseDate(text, TODAY), null, text);
});

test("a Dutch file becomes items to check", () => {
  const { items } = read(
    "Laboratorium Voorbeeld\nDatum;Bepaling;Uitslag;Eenheid;Referentiewaarden\n" +
      "01-02-2030;Ferritine;50;ug/l;20 - 200\n01-02-2030;Voorbeeldstof X;1,5;mmol/l;\n" +
      "01-02-2030;Hematologie;;;\n01-02-2030;CRP;< 5;mg/L;< 10\n01-02-2030;Kalium;?;mmol/L;\n01-02-2030;Natrium;140;;130-150\n",
  );
  assert.deepEqual(
    items.map((i) => [i.test, i.name, i.value, i.unit, i.ref_low, i.ref_high, i.problem]),
    [
      ["ferritin", "Ferritine", 50, "µg/L", 20, 200, null],
      ["custom", "Voorbeeldstof X", 1.5, "mmol/L", null, null, null],
      ["crp", "CRP", null, "mg/L", null, 10, "inexact"],
      ["potassium", "Kalium", null, "mmol/L", null, null, "unreadable"],
      ["sodium", "Natrium", 140, "", 130, 150, "unit"],
    ],
  );
  assert.ok(items.every((i) => i.date === "2030-02-01"));
});

test("an English file with separate bounds; quantities of another sample stay their own test", () => {
  const { items } = read('Test Name,Result,Units,Ref Low,Ref High\nSodium,140,mmol/L,130,150\n"Sodium, urine",50,mmol/L,,\nGlucose,5,mmol/L,,\n');
  assert.deepEqual(items.map((i) => [i.test, i.ref_low, i.ref_high, i.date]), [["sodium", 130, 150, null], ["custom", null, null, null], ["custom", null, null, null]]);
});

test("what does not fit is left open, never read as something else", () => {
  const one = (text) => read(text).items[0];
  // The unit in the value cell and in its own column contradict.
  assert.equal(one("Test;Value;Unit\nA;5,5 mmol/L;g/dL").problem, "unreadable");
  assert.equal(one("Test;Value;Unit\nA;5,5 mmol/l;mmol/L").problem, null);
  assert.equal(one("Test;Value;Unit\nA;1 234;mg/L").value, null);
  // A decimal comma that split the cell, with and without room in the header.
  assert.deepEqual([one("Test,Value,Unit,Reference\nHb,8,5,mmol/L,7,5-10,0")].map((i) => [i.value, i.unit, i.ref_low, i.problem]), [[null, "", null, "unreadable"]]);
  assert.equal(one("Test,Value,Unit,Reference,Note\nHb,8,5,mmol/L,7.5-10").problem, "unreadable");
  assert.equal(one(`Test;Value;Unit\nA;5;${"x".repeat(31)}`).problem, "unit");
  assert.equal(one("Test;Value;Unit\nA;5;x10 /L").problem, "unit"); // its power is gone
  // A reference that cannot be read is said, not dropped; half a pair of bounds neither.
  assert.equal(one("Test;Value;Unit;Reference\nA;5;g/L;3-5-7").unclear, "3-5-7");
  assert.deepEqual([one("Test;Value;Unit;Ref low;Ref high\nA;5;g/L;1 000;2000")].map((i) => [i.ref_low, i.ref_high, i.unclear]), [[null, null, "1 000 – 2000"]]);
  // Split rows that a missing or empty last cell hides; a file with semicolons has none.
  const split = read("Test,Value,Flag,Unit,Reference,Remark\nFerritin,45,5,H,µg/L,30-400,\nHb,8,5,,mmol/L\nSodium,140,,mmol/L,130-150,\n").items;
  assert.deepEqual(split.map((i) => [i.value, i.problem]), [[null, "unreadable"], [null, "unreadable"], [140, null]]);
  assert.equal(one("Test;Uitslag;Eenheid\nHb;8,5;mmol/L;H").value, 8.5);
  assert.equal(one("Test;Uitslag;Eenheid;Referentie\nHb;8,5;mmol/L;13,5-17,5 g/dL").unclear, "13,5-17,5 g/dL");
  assert.equal(one("Test;Uitslag;Eenheid\nHematocriet;0,45;l/l").unit, "L/L");
  // A ratio is not the test itself, and a person's name is not a test.
  assert.equal(one("Test;Value;Unit\nCholesterol/HDL;4;ratio").test, "custom");
  assert.equal(one("Naam;Bepaling;Uitslag;Eenheid\nperson-a;Natrium;140;mmol/L").name, "Natrium");
});

test("one date holds for all only when the file names no other", () => {
  const dates = (...days) => {
    const { shared, items } = read(`Date;Test;Value;Unit\n${days.map((d) => `${d};A;5;g/L`).join("\n")}`);
    return [shared, items.map((i) => i.date)];
  };
  assert.deepEqual(dates("13/01/2030", "02/03/2029"), [false, ["2030-01-13", null]]);
  assert.deepEqual(dates("13/01/2030", ""), [true, ["2030-01-13", "2030-01-13"]]);
  assert.deepEqual(dates("01-02-2030", "01-13-2030"), [false, [null, "2030-01-13"]]);
  assert.deepEqual(dates("01/02/2030", "01/02/2030"), [true, [null, null]]);
});

test("a file without the columns, or without results, says so", () => {
  assert.equal(read("a;b\n1;2").problem, "columns");
  assert.equal(read("").problem, "columns");
  assert.equal(read("Test;Uitslag\n").problem, "empty");
});

test("a result that is there already is marked, by day, test, value and unit", () => {
  const stored = [{ date: "2030-02-01", test: "custom", name: "voorbeeldstof x", value: 1.5, unit: "mmol/L" }, { date: "2030-02-01", test: "sodium", name: "Sodium", value: 140, unit: "mmol/L" }];
  const item = { date: "2030-02-01", test: "custom", name: "Voorbeeldstof X", value: 1.5, unit: "mmol/L" };
  const marks = markStored([item, { ...item, date: "2030-02-02" }, { ...item, name: "Other" }, { ...item, value: 2 }], stored);
  assert.deepEqual(marks, [true, false, false, false]);
  // Another way to write the unit, and the same line twice in the file.
  assert.deepEqual(markStored([{ ...item, value: 3, unit: "µg/L" }], [{ ...item, value: 3, unit: "ug/l" }]), [true]);
  assert.deepEqual(markStored([{ ...item, value: 9 }, { ...item, value: 9 }], []), [false, true]);
});

// A made-up page: each line as [y, [x, text], …], 10 points high, 5 points a character.
const page = (...lines) => lines.flatMap(([y, ...cells]) => cells.map(([x, text, more = {}]) => ({ text, x, y, width: text.length * 5, size: 10, ...more })));
const HEAD = [700, [50, "Bepaling"], [200, "Uitslag"], [260, "Eenheid"], [340, "Referentiewaarden"]];
const pdf = (...pages) => readPages(pages, { today: TODAY });
const brief = ({ items }) => items.map((i) => [i.test, i.name, i.value, i.unit, i.ref_low, i.ref_high, i.problem]);

test("a PDF table is read by the place of its columns", () => {
  const found = pdf(
    page([760, [50, "Geboortedatum: 01-01-1990"]], [745, [50, "Datum afname:"], [130, "01-02-2030"]], [730, [50, "Afgedrukt: 03-02-2030"]], HEAD, [685, [50, "Ferritine"], [215, "50"], [260, "µg/L"], [340, "20 - 200"]], [670, [50, "Hematologie"]], [655, [50, "Natrium"], [340, "130-150"], [260, "mmol/L"], [205, "140"]]),
    page([700, [50, "CRP"], [205, "< 5"], [260, "mg/L"]], [300, [50, "Pagina 2 van 2"]]),
  );
  assert.deepEqual(brief(found), [
    ["ferritin", "Ferritine", 50, "µg/L", 20, 200, null],
    ["sodium", "Natrium", 140, "mmol/L", 130, 150, null],
    ["crp", "CRP", null, "mg/L", null, null, "inexact"],
  ]);
  assert.ok(found.shared && found.items.every((i) => i.date === "2030-02-01"));
});

test("a PDF leaves open what its layout does not settle", () => {
  // A wrapped name is one name; text in another column (the previous result) is not the value.
  const old = [700, [50, "Test"], [150, "Vorige uitslag"], [260, "Uitslag"], [320, "Eenheid"]];
  assert.deepEqual(brief(pdf(page(old, [685, [50, "Natrium"], [160, "9"], [265, "50"], [320, "mmol/L"]], [673, [50, "(urine)"]], [650, [50, "Kalium"], [160, "8"], [320, "mmol/L"]]))), [
    ["custom", "Natrium (urine)", 50, "mmol/L", null, null, "name"],
    ["potassium", "Kalium", null, "mmol/L", null, null, "unreadable"],
  ]);
  // One cell under two columns.
  assert.equal(pdf(page(HEAD, [685, [50, "Natrium"], [205, "140 mmol/L 130"]])).items[0].problem, "unreadable");
  // A unit that runs into the reference is no unit.
  assert.equal(pdf(page(HEAD, [685, [50, "Natrium"], [205, "140"], [260, "mmol/L 130-150"]])).items[0].problem, "unit");
  // Two days the sample can be from: neither.
  assert.equal(pdf(page([760, [50, "Afname 01-02-2030"]], [745, [50, "Afname 02-02-2030"]], HEAD, [685, [50, "Natrium"], [205, "140"], [260, "mmol/L"]])).items[0].date, null);
});

test("a raised 9 in a PDF is a power, and names can stand under no header", () => {
  const found = pdf(page([700, [200, "Uitslag"], [260, "Eenheid"]], [685, [50, "Leukocyten"], [205, "5,5"], [260, "10"], [270, "9", { y: 689, size: 6, width: 3 }], [273, "/L"]]));
  assert.deepEqual(brief(found), [["leukocytes", "Leukocyten", 5.5, "10^9/L", null, null, null]]);
});

test("a PDF never joins what does not belong together", () => {
  const values = (...rows) => brief(pdf(page(HEAD, ...rows))).map(([, name, value, unit, low, high, problem]) => [name, value, unit, low, high, problem]);
  // A footnote mark behind a number, and a word printed twice or over another.
  assert.deepEqual(values([685, [50, "Natrium"], [205, "4.2"], [220, "1", { y: 689, size: 6, width: 3 }], [260, "mmol/L"], [340, "3.5 - 5.0"], [385, "2", { y: 689, size: 6, width: 3 }]]), [["Natrium", null, "mmol/L", null, null, "unreadable"]]);
  assert.deepEqual(values([685, [50, "Natrium"], [205, "12"], [205.3, "12"], [260, "mmol/L"]]), [["Natrium", 12, "mmol/L", null, null, null]]);
  assert.equal(values([685, [50, "Natrium"], [205, "12"], [208, "34"], [260, "mmol/L"]])[0][5], "unreadable");
  // A flag without a header, and a number at the far side of its column.
  assert.deepEqual(values([685, [50, "Natrium"], [205, "155"], [245, "H"], [260, "mmol/L"]]), [["Natrium", 155, "mmol/L", null, null, null]]);
  assert.equal(values([685, [50, "Natrium"], [238, "140", { width: 14 }], [260, "mmol/L"]])[0][1], 140);
  // Names over two lines, with the values beside the middle, the last or the first one.
  const wrapped = [["Glucose", 5, "mmol/L", null, null, null], ["Cholesterol totaal", 6.1, "mmol/L", null, null, "name"], ["Natrium", 140, "mmol/L", null, null, null]];
  const [first, last] = [[685, [50, "Glucose"], [205, "5,0"], [260, "mmol/L"]], [630, [50, "Natrium"], [205, "140"], [260, "mmol/L"]]];
  assert.deepEqual(values(first, [664, [50, "Cholesterol"]], [658, [205, "6,1"], [260, "mmol/L"]], [652, [50, "totaal"]], last), wrapped);
  assert.deepEqual(values(first, [664, [50, "Cholesterol"]], [652, [50, "totaal"], [205, "6,1"], [260, "mmol/L"]], last), wrapped);
  assert.deepEqual(values(first, [664, [50, "Cholesterol"], [205, "6,1"], [260, "mmol/L"]], [652, [50, "totaal"]], last), wrapped);
  assert.deepEqual(values([685, [205, "5"], [260, "mmol/L"]]), [["?", 5, "mmol/L", null, null, "name"]]);
});

test("a result of another sample than blood is not taken for the listed test", () => {
  const { items } = read("Test;Uitslag;Eenheid;Materiaal\nUrine;;;\nNatrium;50;mmol/L;\nBloed;;;\nNatrium;140;mmol/L;serum\nKalium;30;mmol/L;24-uurs urine");
  assert.deepEqual(items.map((i) => i.problem), ["name", null, "name"]);
  const row = (y) => [y, [50, "Natrium"], [205, "5"], [260, "mmol/L"]];
  assert.deepEqual(brief(pdf(page(HEAD, [685, [50, "Urineonderzoek"]], row(655), row(630), [600, [50, "Hematologie"]], row(570)))).map((i) => i[6]), ["name", "name", null]);
});

test("another sample holds until a heading says otherwise", () => {
  const row = (y, name) => [y, [50, name], [205, "5"], [260, "mmol/L"]];
  const last = (...rows) => brief(pdf(page(HEAD, ...rows))).at(-1)[6];
  // Not ended by a longer name, a page number or a remark; set by a wide heading, too.
  assert.equal(last([685, [50, "Urine"]], row(655, "Albumine/kreatinine"), [643, [50, "ratio"]], row(600, "Natrium")), "name");
  assert.equal(last([685, [50, "Urine"]], row(655, "Kreatinine"), [625, [50, "Pagina 2 van 2"]], row(595, "Natrium")), "name");
  assert.equal(last([685, [50, "Materiaal:"], [205, "Urine"]], row(655, "Natrium")), "name");
  assert.equal(last([685, [50, "Klinische chemie urine (portie, ochtend)", { width: 200 }]], row(655, "Natrium")), "name");
  assert.equal(last([685, [50, "Urine"], [150, "Afname: 01-02-2030 08:10"]], row(655, "Natrium")), "name");
  assert.equal(brief(pdf(page([740, [50, "Materiaal: urine"]], HEAD, row(655, "Natrium"))))[0][6], "name");
  for (const words of [["Urine", "portie"], ["Urine", "24 uur"]]) assert.equal(last([685, [50, words[0]], [205, words[1]]], row(655, "Natrium")), "name");
  assert.equal(last([685, [50, "Urine: bloed en eiwit"]], row(655, "Natrium")), "name");
  assert.equal(last([685, [50, "Urine"]], [660, [50, "Bloed (erytrocyten)"]], row(635, "Natrium")), "name");
  assert.equal(brief(pdf(page([740, [50, "Aanvrager: huisartsenpraktijk"], [300, "Materiaal: urine"]], HEAD, row(655, "Natrium"))))[0][6], "name");
  assert.equal(read("Aanvrager: huisartsenpraktijk person-a;Materiaal: urine\nTest;Uitslag;Eenheid\nNatrium;80;mmol/L").items[0].problem, "name");
  assert.equal(last([685, [50, "Urine"]], [660, [50, "Chemie"]], row(635, "Natrium")), "name");
  // A result of urine between those of blood says nothing about its neighbours.
  assert.equal(last(row(685, "Albumine urine"), row(655, "Natrium")), null);
  assert.equal(last([685, [50, "Urine"]], row(655, "Kreatinine"), [625, [50, "Bloed"]], row(595, "Natrium")), null);
  const { items } = read("Test,Value,Unit\nUrinalysis,,\nWBC,3,/hpf\nRemark: none,,\nSodium,80,mmol/L");
  assert.deepEqual(items.map((i) => i.problem), ["name", "name"]);
});

test("ordinary lines around the results cost no result", () => {
  const row = (y, name) => [y, [50, name], [205, "5"], [260, "mmol/L"]];
  const all = (...rows) => brief(pdf(page(HEAD, ...rows))).map((i) => [i[1], i[6]]);
  assert.deepEqual(all([685, [50, "Lipid profile"]], row(673, "HDL"), [661, [50, "Full blood count"]], row(649, "Hb"), [637, [50, "Nieren"]], row(625, "eGFR"), [613, [50, "Einde rapport"]]), [["HDL", null], ["Hb", null], ["eGFR", null]]);
  // "Normal" is a result here, no column name; the table goes on.
  const normal = pdf(page(HEAD, [685, [50, "Bilirubine"], [205, "normaal"], [340, "normaal"]], row(660, "Kalium")));
  assert.deepEqual([normal.partial, normal.items.map((i) => i.problem)], [false, ["inexact", null]]);
  const person = [760, [50, "Geboortedatum"], [130, "03-04-1990"], [250, "Rapportdatum"], [340, "02-02-2030"]];
  const second = pdf(page(HEAD, row(660, "Natrium")), page(person, row(660, "Kalium")));
  assert.deepEqual([second.partial, second.items.length], [false, 2]);
  for (const label of ["Vorige afname", "Vorig onderzoek afname", "Eerdere afname", "Laatste afname"]) assert.equal(pdf(page([760, [50, `${label}: 05-01-2029`]], HEAD, row(660, "Kalium"))).items[0].date, null);
  assert.deepEqual(all([672, [50, "Vitamine D status"]], row(660, "totaal")), [["Vitamine D status totaal", "name"]]);
  assert.deepEqual(brief(pdf(page(HEAD, [685, [50, "eGFR"], [205, "90"], [260, "mL/min/1.73m2"], [326, "H", { size: 7, width: 5 }]])))[0][6], "unit");
  assert.equal(brief(pdf(page(HEAD, [685, [50, "Natrium"], [205, "155"], [221, "H", { size: 7, width: 5 }], [260, "mmol/L"]])))[0][2], 155);
});

test("a mark in a PDF is seen by its place too, not only by its size", () => {
  const one = (...cells) => brief(pdf(page(HEAD, [685, ...cells])))[0];
  const up = (more) => ({ y: 689, width: 5, ...more });
  const unit = [260, "mmol/L"];
  for (const more of [up({}), up({ size: 9 }), { size: 6, width: 3 }]) assert.equal(one([50, "Natrium"], [205, "4.2"], [220, "1", more], unit)[6], "unreadable");
  assert.deepEqual(one([50, "eGFR"], [70, "2", up({ size: 6 })], [205, "90"], [260, "ml/min/1,73 m"], [325, "2", up({ size: 6 })]), ["egfr", "eGFR", 90, "ml/min/1,73 m2", null, null, "name"]);
  assert.equal(one([50, "Natrium"], [205, "140"], unit, [290, "1", up({ size: 6 })])[6], "unit");
  // An index below the line is part of the name; a column in a smaller type is no mark.
  assert.equal(one([50, "HbA"], [65, "1c", { y: 683, size: 6, width: 6 }], [205, "38"], [260, "mmol/mol"])[0], "hba1c");
  assert.deepEqual(one([50, "Natrium"], [205, "140"], unit, [340, "135", { y: 686, size: 8, width: 12 }], [354, "-", { y: 686, size: 8, width: 3 }], [359, "145", { y: 686, size: 8, width: 12 }]).slice(4), [135, 145, null]);
});

test("a loose line beside a name in a PDF leaves the name open", () => {
  const names = (...rows) => brief(pdf(page(HEAD, ...rows))).map(([, name, , , , , problem]) => [name, problem]);
  const row = (y, name) => [y, [50, name], [205, "5"], [260, "mmol/L"]];
  for (const [first, second] of [["Hemoglobine", "A1c"], ["Cholesterol", "HDL"]]) assert.deepEqual(names(row(685, first), [673, [50, second]]), [[first, "name"]]);
  assert.deepEqual(names([685, [50, "Non-HDL"]], row(673, "Cholesterol")), [["Cholesterol", "name"]]);
  assert.deepEqual(names([685, [50, "Glucose"]], row(673, "(nuchter)")), [["Glucose (nuchter)", "name"]]);
  // A heading over some results is no part of a name.
  assert.deepEqual(names([685, [50, "Nierfunctie"]], row(673, "eGFR"), [661, [50, "Lipiden"]], row(649, "Kalium")), [["eGFR", null], ["Kalium", null]]);
});

test("two references for one result in a PDF are left open", () => {
  const { items } = pdf(page(HEAD, [685, [50, "Hemoglobine"], [205, "9"], [260, "mmol/L"], [340, "8,5-11,0"]], [673, [340, "7,5-10,0"]], [661, [50, "Natrium"], [205, "140"], [260, "mmol/L"], [340, "135-145"]]));
  assert.deepEqual(items.map((i) => [i.name, i.ref_low, i.unclear]), [["Hemoglobine", null, "8,5-11,0 / 7,5-10,0"], ["Natrium", 135, null]]);
});

test("the results of two days in one PDF keep their own day", () => {
  const row = (name) => [685, [50, name], [205, "5"], [260, "mmol/L"]];
  const first = page([760, [50, "Afnamedatum: 01-02-2030"]], HEAD, row("Natrium"));
  const second = page([760, [50, "Afnamedatum: 05-01-2029"]], HEAD, row("Kalium"));
  const days = ({ shared, items }) => [shared, items.map((i) => i.date)];
  assert.deepEqual(days(pdf(first, second, page(HEAD, row("CRP")))), [false, ["2030-02-01", "2029-01-05", null]]);
  assert.deepEqual(days(pdf(first, page(row("Kalium")))), [true, ["2030-02-01", "2030-02-01"]]);
  // What the next page says of the person is no result, nor is that line another table.
  const person = [760, [50, "Leeftijd"], [205, "34"], [260, "jaar"]];
  assert.equal(pdf(first, page(person, HEAD, row("Kalium"))).items.length, 2);
  assert.equal(pdf(first, page(person, row("Kalium"))).items.length, 2);
  assert.equal(pdf(page([760, [50, "Naam"], [120, "person-a"], [300, "Datum"], [360, "03-02-2030"]], HEAD, row("Kalium"))).partial, false);
  assert.equal(pdf(page([760, [50, "Collected: 02-01-2030"]], HEAD, row("Kalium"))).items[0].date, null);
});

test("a day counts only right behind its label", () => {
  const row = [685, [50, "Natrium"], [205, "140"], [260, "mmol/L"]];
  for (const text of ["Afname: veneus Rapportdatum: 15-02-2030", "Collected by: nurse Date of birth: 01-02-1990"]) {
    assert.equal(pdf(page([760, [50, text]], HEAD, row)).items[0].date, null, text);
  }
  for (const text of ["Afnamedatum: 01-02-2030", "Datum van afname 01-02-2030 08:15", "Collection date: 2030-02-01", "Afgenomen op 01-02-2030"]) {
    assert.equal(pdf(page([760, [50, text]], HEAD, row)).items[0].date, "2030-02-01", text);
  }
});

test("a table this reader does not know is not read, and that is said", () => {
  const row = [685, [50, "Natrium"], [205, "140"], [260, "mmol/L"]];
  const several = page([700, [50, "Bepaling"], [150, "05-01-2029"], [260, "Eenheid"], [340, "10-10-2028"]], [685, [50, "Kalium"], [160, "9"], [260, "mmol/L"], [350, "8"]]);
  const both = pdf(page(HEAD, row), several);
  assert.deepEqual([both.items.map((i) => i.name), both.partial], [["Natrium"], true]);
  assert.equal(pdf(page(HEAD, row)).partial, false);
  assert.equal(pdf(several).problem, "columns");
  // Two results on a line: side by side, or two days.
  assert.equal(pdf(page([700, [50, "Test"], [100, "Uitslag"], [150, "Eenheid"], [250, "Test"], [300, "Uitslag"], [350, "Eenheid"]], row)).problem, "columns");
  assert.equal(read("Bepaling;Uitslag;Uitslag;Eenheid\nNatrium;9;140;mmol/L").problem, "columns");
});

test("a PDF without words is a scan; one without the columns says so", () => {
  assert.equal(pdf([], []).problem, "scan");
  assert.equal(pdf(page([700, [50, "Beste lezer"]])).problem, "columns");
});

const copied = (...pages) => readCopied(pages.map(({ date = "", results }) => ({ date, results: results.map((r) => ({ name: "Ferritin", value: "50", unit: "\u00b5g/L", range: "", date: "", sample: "", ...r })) })), { today: TODAY });

test("a copied column without a readable date does not get the date of another column", () => {
  const days = ({ shared, items }) => [shared, items.map((i) => i.date)];
  const [known, lost] = [{ date: "01-02-2030" }, { value: "60" }];
  assert.deepEqual(days(copied({ results: [known, lost] })), [false, ["2030-02-01", null]]);
  assert.deepEqual(days(copied({ date: "03-02-2030", results: [known, lost] })), [false, ["2030-02-01", null]]);
  // Without columns per date the page's day holds for all, on a page without one too.
  assert.deepEqual(days(copied({ date: "01-02-2030", results: [lost, lost] }, { results: [lost] })), [true, ["2030-02-01", "2030-02-01", "2030-02-01"]]);
  assert.deepEqual(days(copied({ results: [known, known] })), [true, ["2030-02-01", "2030-02-01"]]);
});

test("a copied result of another sample stays to be checked behind a missing unit", () => {
  const [item, blood] = copied({ results: [{ name: "Sodium", value: "40", unit: "", sample: "urine" }, { name: "Sodium", value: "140", unit: "mmol/L", sample: "serum" }] }).items;
  assert.deepEqual([item.problem, item.guessed], ["unit", true]);
  assert.deepEqual([blood.problem, blood.guessed], [null, false]);
});
