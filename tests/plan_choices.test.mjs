// #339: the plan builder's choices follow from each other: the main race sets the sport (and a
// trail race the type), the sport and distance set the methods, and without a main race only a
// method that works without one. Made-up methods and races.
import assert from "node:assert/strict";
import test from "node:test";

const { allowedSports, allowedTypes, fitChoices, choicesFit, forAnotherRace, methodsMayChange, offeredMethods } = await import(
  "../src/vibesynergy/portal/static/js/plan_choices.js"
);

const SPORTS = {
  run: { distances: ["5k", "10k", "half", "marathon", "ultra"], default: "half", types: ["road", "trail"] },
  triathlon: { distances: ["sprint", "olympic", "half", "full"], default: "olympic", types: ["road"] },
  ride: { distances: ["gran_fondo"], default: "gran_fondo", types: ["road"] },
};
const METHODS = {
  wide: { id: "wide", season: true, sports: ["run", "triathlon", "ride"] },
  runner: { id: "runner", season: true, sports: ["run"], distances: { run: ["half", "marathon"] } },
  partial: { id: "partial", season: true, sports: ["run"], missing: ["phases"] },
  stayfit: { id: "stayfit", season: true, sports: ["run"], no_race: true },
};
const RACE_SPORTS = { run: ["run"], trail: ["run"], triathlon: ["triathlon"], ride: ["ride"] };
const RACE_TYPES = { trail: "trail" };
const ctx = (race, methods = METHODS) => ({ race, raceSports: RACE_SPORTS, raceTypes: RACE_TYPES, sports: SPORTS, methods });

test("the main race narrows the sports and the types", () => {
  assert.deepEqual(allowedSports("triathlon", RACE_SPORTS, Object.keys(SPORTS)), ["triathlon"]);
  assert.deepEqual(allowedSports("duathlon", RACE_SPORTS, Object.keys(SPORTS)), Object.keys(SPORTS));
  assert.deepEqual(allowedSports(null, RACE_SPORTS, ["run"]), ["run"]);
  assert.deepEqual(allowedTypes("trail", RACE_TYPES, ["road", "trail"]), ["trail"]);
  assert.deepEqual(allowedTypes("run", RACE_TYPES, ["road", "trail"]), ["road", "trail"]);
});

test("the methods on offer fit the sport and distance, and the goal", () => {
  const s = { goal: { race: "r" }, sport: "run", distance: "10k" };
  assert.deepEqual(offeredMethods(s, METHODS), ["wide", "stayfit"]);
  assert.deepEqual(offeredMethods({ ...s, distance: "marathon" }, METHODS), ["wide", "runner", "stayfit"]);
  assert.deepEqual(offeredMethods({ ...s, goal: { none: true } }, METHODS), ["stayfit"]);
  assert.deepEqual(offeredMethods({ ...s, goal: { none: true } }, {}, ["wide"]), []);
  assert.deepEqual(offeredMethods(s, {}, ["wide"]), ["wide"]);
});

test("a triathlon race moves a run plan to triathlon, its distance and a method that fits", () => {
  const s = { goal: { race: "r" }, sport: "run", distance: "marathon", type: "road", method: "runner" };
  const { settings, changes } = fitChoices(s, ctx({ id: "r", sport: "triathlon" }));
  assert.equal(settings.sport, "triathlon");
  assert.equal(settings.distance, "olympic");
  assert.equal(settings.method, "wide");
  assert.deepEqual(changes.map((c) => c.key), ["sport", "method"]);
  assert.ok(choicesFit(settings, ctx({ id: "r", sport: "triathlon" })));
});

test("a trail race sets the trail type", () => {
  const s = { goal: { race: "r" }, sport: "run", distance: "ultra", type: "road", method: "wide" };
  const { settings, changes } = fitChoices(s, ctx({ id: "r", sport: "trail" }));
  assert.equal(settings.type, "trail");
  assert.deepEqual(changes, [{ key: "type", from: "road", to: "trail" }]);
});

test("no race keeps only a method that works without one, or none", () => {
  const s = { goal: { none: true }, sport: "run", distance: "10k", type: "road", method: "wide" };
  assert.equal(fitChoices(s, ctx(null)).settings.method, "stayfit");
  const without = { wide: METHODS.wide, runner: METHODS.runner };
  const { settings, changes } = fitChoices(s, ctx(null, without));
  assert.equal(settings.method, "");
  assert.deepEqual(changes, [{ key: "method", from: "wide", to: "" }]);
  assert.equal(choicesFit(settings, ctx(null, without)), false);
});

test("choices that fit are left as they are", () => {
  const s = { goal: { race: "r" }, sport: "run", distance: "half", type: "road", method: "runner" };
  assert.deepEqual(fitChoices(s, ctx({ id: "r", sport: "run" })), { settings: s, changes: [] });
});

test("a new main race's name only suggests a sport; a whole-word triathlon may preselect", async () => {
  const { sportFromName, triathlonByName } = await import("../src/vibesynergy/portal/static/js/plan_choices.js");
  const words = [["other", "\\bswim\\s?-?run\\b"], ["triathlon", "\\btriat|\\bironman\\b"], ["ride", "\\bride\\b|\\bcycl"], ["run", "\\brun\\b|\\b\\d+k\\b"]];
  assert.equal(sportFromName("Lakeside Triathlon", words), "triathlon");
  assert.equal(sportFromName("Synthetic 10K", words), "run");
  assert.equal(sportFromName("Rondje Pride Run", words), "run");
  assert.equal(sportFromName("Swimrun Lakeside", words), null);
  assert.equal(sportFromName("Hometown race", words), null);
  const tri = "\\b(?:halve\\s+)?tria(?:th|t)lon\\b|\\bironman\\b";
  assert.ok(triathlonByName("Halve triathlon Lakeside", tri));
  assert.ok(!triathlonByName("Triathlondag", tri));
  assert.ok(!triathlonByName("Lakeside triathlon", ""));
});

test("a custom distance is judged by the band of its kilometres", async () => {
  const { judgedDistance, offeredMethods } = await import("../src/vibesynergy/portal/static/js/plan_choices.js");
  const bands = { run: { by: "run", bands: [{ distance: "10k", upto_km: 15 }, { distance: "half", upto_km: 30 }] } };
  const s = { sport: "run", distance: "custom", custom: { run_km: 21 } };
  assert.equal(judgedDistance(s, bands), "half");
  assert.equal(judgedDistance({ ...s, custom: {} }, bands), "custom");
  assert.equal(judgedDistance({ ...s, custom: { run_km: 500 } }, bands), "custom");
  const methods = { a: { id: "a", season: true, sports: ["run"], distances: { run: ["half"] } } };
  assert.deepEqual(offeredMethods(s, methods, [], bands), ["a"]);
});

test("custom kilometres that fall in another band change the methods on offer (#969)", () => {
  const bands = { run: { by: "run", bands: [{ upto_km: 15, distance: "10k" }, { upto_km: 30, distance: "half" }] } };
  const at = (km) => ({ sport: "run", distance: "custom", custom: { run_km: km } });
  assert.equal(methodsMayChange(at(8), at(12), bands), false);
  assert.equal(methodsMayChange(at(8), at(21), bands), true);
  assert.equal(methodsMayChange({ sport: "run", distance: "10k" }, at(8), bands), true);
});

test("the kilometres of a custom distance stay with the race they were given for", () => {
  const old = { goal: { race: "race-a" }, sport: "run", distance: "custom", custom: { run_km: 15 } };
  assert.deepEqual(forAnotherRace(old, { ...old, goal: { race: "race-b" } }).custom, {});
  assert.deepEqual(forAnotherRace(old, { ...old, goal: { new: { name: "New run" } } }).custom, {});
  assert.deepEqual(forAnotherRace(old, { ...old, hours_max: 8 }).custom, { run_km: 15 });
  assert.deepEqual(forAnotherRace(old, { ...old, goal: { none: true } }).custom, { run_km: 15 });
});

test("15 km and 10 miles are chosen by name and kept as a custom distance (#1238)", async () => {
  const { customOf, distancesOf, methodsMayChange, shownDistance, storedAsCustom } = await import("../src/vibesynergy/portal/static/js/plan_choices.js");
  const all = ["5k", "10k", "half", "marathon", "ultra", "custom"];
  assert.deepEqual(distancesOf("run", all), ["5k", "10k", "15k", "10mi", "half", "marathon", "ultra", "custom"]);
  assert.deepEqual(distancesOf("triathlon", ["sprint", "half", "custom"]), ["sprint", "half", "custom"]);
  const at = (km, sport = "run") => ({ sport, distance: "custom", custom: { run_km: km } });
  assert.deepEqual([15, 16.1, 16.09344, 16, 14.5, 17].map((km) => shownDistance(at(km))), ["15k", "10mi", "10mi", "custom", "custom", "custom"]);
  assert.equal(shownDistance(at(15, "triathlon")), "custom");
  assert.equal(shownDistance({ sport: "run", distance: "half" }), "half");
  // The one just picked brings its own kilometres, whatever the field still holds.
  assert.deepEqual(customOf("15k", at(12), { run_km: 12 }), { run_km: 15 });
  assert.deepEqual(customOf("10mi", at(16), { run_km: 16 }), { run_km: 16.09344 });
  assert.deepEqual(customOf("10mi", at(15), { run_km: 15 }), { run_km: 16.09344 });
  assert.deepEqual(customOf("15k", at(15), { run_km: 12 }), { run_km: 12 }); // typed after it
  assert.deepEqual(customOf("10mi", at(16.1), { run_km: 16.1 }), { run_km: 16.1 });
  assert.deepEqual(customOf("custom", at(15), { run_km: 15 }), {});
  assert.deepEqual(customOf("custom", at(12), { run_km: 13 }), { run_km: 13 });
  // 12 and 15 km are in one band: the form is drawn again, so its field shows the 15.
  const bands = { run: { by: "run", bands: [{ distance: "10k", upto_km: 15.5 }] } };
  assert.ok(methodsMayChange(at(12), at(15), bands));
  assert.ok(!methodsMayChange(at(12), at(13), bands));
  assert.deepEqual(["15k", "10mi", "half", "custom"].map((d) => storedAsCustom("run", d)), [true, true, false, false]);
});
