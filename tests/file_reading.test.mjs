// What the browser reads of a PDF for the chat (#1014): its words as lines, in made-up text.
import test from "node:test";
import assert from "node:assert/strict";
import { MAX_PAGES, isPhoto, pageText, readFile } from "../src/vibesynergy/portal/static/js/file_reading.js";

const word = (text, x, y, width = text.length * 5) => ({ text, x, y, width, size: 10 });
const file = (bytes, name = "a.pdf", type = "application/pdf") => new File([bytes], name, { type });

test("words at one height are a line, a wide gap is a tab", () => {
  const items = [word("Easy", 10, 700), word("run", 33, 700), word("45 min", 200, 700), word("Rest", 10, 680)];
  assert.equal(pageText(items), "Easy run\t45 min\nRest");
});

test("a PDF with words goes as text, a scan as pictures of its pages", async () => {
  const pictures = async () => ({ pages: ["one"], partial: false });
  const words = async () => [[word("Week one has three easy runs", 10, 700)]];
  const read = await readFile(file("%PDF-1.7"), { pdf: { words, pictures } });
  assert.equal(read.text, "Week one has three easy runs");
  assert.equal(read.pages, undefined);
  // A page number is not a text.
  const scan = await readFile(file("%PDF-1.7"), { pdf: { words: async () => [[word("12", 10, 20)]], pictures } });
  assert.deepEqual(scan.pages, ["one"]);
  assert.equal(scan.text, undefined);
});

test("a scan with too many pages, a locked PDF and an empty file say why", async () => {
  const words = async () => [[]];
  const pdf = { words, pictures: async () => ({ pages: [], partial: true }) };
  await assert.rejects(readFile(file("%PDF-1.7"), { pdf }), { code: "too_long" });
  const locked = { words: async () => { throw new Error("password"); } };
  await assert.rejects(readFile(file("%PDF-1.7"), { pdf: locked }), { code: "unreadable" });
  await assert.rejects(readFile(file(""), { pdf }), { code: "empty" });
});

test("a text file goes as it is and a phone's photo counts as a photo", async () => {
  const read = await readFile(file("a;b", "plan.csv", "text/csv"), { pdf: {} });
  assert.deepEqual(Object.keys(read), ["file", "name"]);
  assert.equal(isPhoto({ name: "A.HEIC", type: "" }), true);
  assert.equal(isPhoto({ name: "plan.csv", type: "text/csv" }), false);
});

test("a PDF with words on one page and a scan on another misses neither", async () => {
  const scan = Object.assign([], { scan: true });
  const words = async () => [[word("Week one has three easy runs", 10, 700)], scan];
  const pictures = async () => ({ pages: ["one", "two"], partial: false });
  const read = await readFile(file("%PDF-1.7"), { pdf: { words, pictures } });
  assert.deepEqual(read.pages, ["one", "two"]);
  assert.equal(read.text, undefined);
  // A model that reads no pictures gets the words, and which page is not in them.
  const plain = await readFile(file("%PDF-1.7"), { pdf: { words, pictures }, photos: false });
  assert.match(plain.text, /^Week one has three easy runs\n\n\[Page 2 is a picture and was not read\.\]$/);
  const long = async () => [await words().then((all) => all[0]), ...Array(MAX_PAGES).fill(scan)];
  assert.match((await readFile(file("%PDF-1.7"), { pdf: { words: long, pictures } })).text, /Page 21 is a picture/);
});
