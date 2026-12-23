// Lab results from a file (#219): what is read from a CSV on the device. Made-up values only.
import test from "node:test";
import assert from "node:assert/strict";
import { decodeText, markStored, parseAmount, parseDate, parseRange, parseTable, readCsv } from "../src/vibesynergy/portal/static/js/lab_file.js";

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
  for (const text of ["< 5", ">90", "≤ 3", "negatief", "5-10"]) assert.equal(parseAmount(text).problem, "inexact", text);
});

test("a reference range in the ways labs write it", () => {
  assert.deepEqual(parseRange("20 - 200"), [20, 200]);
  assert.deepEqual(parseRange("(3,5–5,5)"), [3.5, 5.5]);
  assert.deepEqual(parseRange("20 tot 200 µg/L"), [20, 200]);
  assert.deepEqual(parseRange("< 200"), [null, 200]);
  assert.deepEqual(parseRange(">= 20"), [20, null]);
  for (const text of ["", "200 - 20", "1.234 - 5", "zie opmerking"]) assert.deepEqual(parseRange(text), [null, null], text);
});

test("a date counts only when it can mean one day, not in the future", () => {
  assert.equal(parseDate("2030-02-01", TODAY), "2030-02-01");
  assert.equal(parseDate("2030-02-01T08:15:00", TODAY), "2030-02-01");
  assert.equal(parseDate("01-02-2030 08:15", TODAY), "2030-02-01");
  assert.equal(parseDate("1.2.2030", TODAY), "2030-02-01");
  assert.equal(parseDate("25/02/2030", TODAY), "2030-02-25");
  assert.equal(parseDate("02/25/2030", TODAY), "2030-02-25");
  assert.equal(parseDate("02/02/2030", TODAY), "2030-02-02");
  for (const text of ["01/02/2030", "31-02-2030", "05-03-2030", "1-2-30", "", "x"]) assert.equal(parseDate(text, TODAY), null, text);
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
});
