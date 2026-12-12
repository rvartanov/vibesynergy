// Display units belong in format.js. Keep exceptions literal-specific: adding another
// hard-coded value to an otherwise exempt module must still fail this guard.
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import test from "node:test";

const root = new URL("../src/vibesynergy/portal/static/js/", import.meta.url);
const unit = /(?:\bkm\/h\b|\/(?:km|mi)\b|\bmin\/km\b|[ °](?:km|kg|mi|lb)\b|°[CF])/;

// Read quoted strings and template text, including nested ${expressions}; comments and
// identifiers never count as visible text. No parser dependency in the plain-module portal.
export function literals(source) {
  const found = [];
  let i = 0;
  function quoted(quote) {
    i++;
    let text = "";
    while (i < source.length) {
      if (source[i] === "\\") { text += source.slice(i, i + 2); i += 2; continue; }
      if (source[i] === quote) { i++; break; }
      if (quote === "`" && source.slice(i, i + 2) === "${") {
        found.push(text); text = ""; i += 2; code(true); continue;
      }
      text += source[i++];
    }
    found.push(text);
  }
  function code(expression = false) {
    let braces = 0;
    while (i < source.length) {
      const c = source[i];
      if (source.slice(i, i + 2) === "//") { const end = source.indexOf("\n", i); i = end < 0 ? source.length : end; }
      else if (source.slice(i, i + 2) === "/*") { const end = source.indexOf("*/", i + 2); i = end < 0 ? source.length : end + 2; }
      else if ('"\'`'.includes(c)) quoted(c);
      else if (c === "{") { braces++; i++; }
      else if (c === "}") { i++; if (expression && braces-- === 0) return; }
      else i++;
    }
  }
  code();
  return found;
}

const allowed = new Map();
function allow(file, texts, reason) {
  assert.ok(reason.length > 10);
  for (const text of texts) allowed.set(`${file}:${text}`, reason);
}
allow("bests_block.js", ["1 km", "5 km", "10 km"], "Fixed benchmark names, not a measured distance.");
allow("race_predictions.js", ["5 km", "10 km", "50 km"], "Fixed race categories, like Mile and Marathon.");
allow("plan_builder.js", ["5 km", "10 km"], "Fixed event categories supplied to the plan builder.");
allow("chat_intro.js", ["What is my predicted time for the 10 km?"], "A question about the fixed 10 km event category.");
allow("purpose_mark.js", ["s/km"], "SI data unit used to select the pace formatter.");
allow("settings_system.js", ["km, min/km, km/h", "mi, min/mi, mph", "Celsius (°C)", "Fahrenheit (°F)", "km/h"], "Names of the selectable units themselves.");
allow("sport_units.js", ["km/h", "/km", "/mi"], "Sport unit dispatch; values go through format.js.");
for (const file of ["training_analysis.js", "zone_presentation.js"]) {
  allow(file, ["km/h"], "Unit comparison chooses Speed or Pace, not a displayed value.");
}
allow("weather_units.js", ["°F", "°C", " km/h"], "Shared weather formatter already reads the active localisation.");
// Input contracts are separate from display formatting (issue #436, step 3). Keep the
// precise existing labels until prefill AND submission can change together.
allow("calendar_item.js", ["Give the distance in km, for example 10."], "Existing metric input validation; convert with the input contract in step 3.");
allow("pages/gear.js", ["Every … km"], "Existing metric maintenance input; convert submission with the label in step 3.");
allow("pages/zones.js", ["Minutes and seconds per km, for example 5:30.", "/km"], "Existing metric threshold input; convert parsing with the label in step 3.");
allow("strength_baseline.js", ["Weight in kg", "Max (1RM) in kg", "Enter the weight in kg, or tick bodyweight.", "Enter the max in kg, or leave it empty."], "Existing metric strength inputs; convert prefill and submission together in step 3.");
// SQL examples intentionally expose storage units, not portal display formatting.
allow("pages/sql.js", [
  "SELECT substr(local_date, 1, 7) AS month,\n       round(sum(distance_m) / 1000, 1) AS km,\n       count(*) AS runs\nFROM activity_unified\nWHERE sport LIKE '%run%'\nGROUP BY month\nORDER BY month",
  "SELECT local_date, sport, name,\n       round(coalesce(moving_s, elapsed_s) / 3600.0, 2) AS hours,\n       round(distance_m / 1000, 1) AS km, avg_hr\nFROM activity_unified\nORDER BY coalesce(moving_s, elapsed_s) DESC\nLIMIT 20",
  "SELECT substr(measured_at, 1, 7) AS month, round(avg(value), 1) AS kg, count(*) AS weigh_ins\nFROM body_measurement\nWHERE metric = 'body.weight' AND source = 'withings'\nGROUP BY month\nORDER BY month",
], "Executable SQL examples explicitly return metric columns.");

function files(dir) {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    if (["vendor", "vendored", "i18n"].includes(entry.name)) return [];
    const path = new URL(entry.name + (entry.isDirectory() ? "/" : ""), dir);
    return entry.isDirectory() ? files(path) : entry.name.endsWith(".js") && !["format.js", "i18n.js"].includes(entry.name) ? [path] : [];
  });
}

test("unit guard recognises literals, nested templates and display divisions", () => {
  for (const source of ['"12 km"', '`' + '${n / 1000} km`', '`' + '${ok ? `${n} kg` : ""}`', '"km/h"', '"/km"', '"min/km"', '"°C"', '"°F"', '"1 mi"', '"2 lb"']) {
    assert.ok(literals(source).some((text) => unit.test(text)), source);
  }
  assert.ok(!literals('// 12 km\nconst km = 1; /* °C */ "okay"').some((text) => unit.test(text)));
});

test("portal display units use the localisation helpers", () => {
  const failures = [];
  for (const path of files(root)) {
    const name = fileURLToPath(path).slice(fileURLToPath(root).length);
    for (const text of literals(readFileSync(path, "utf8"))) {
      if (unit.test(text) && !allowed.has(`${name}:${text}`)) failures.push(`${name}: ${JSON.stringify(text)}`);
    }
  }
  assert.deepEqual(failures, [], "Use format.js, or document a literal-specific non-display exception.");
});
