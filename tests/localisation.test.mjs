// Localisation (#436): one region fills every display part; each part can differ on its own.
// Synthetic values only. The server's twin is core/localisation.py (tests/test_localisation.py).
import assert from "node:assert/strict";
import test from "node:test";

import {
  dayDateTime, elevation, firstWeekday, height, km, localisation, metricUnit, number, pace, regionParts,
  setLocalisation, speed, userDate, userDateTime, userTime, valueParts, weekStartOf, weight,
} from "../src/vibesynergy/portal/static/js/format.js";

const MOMENT = "2026-12-09T18:30:00Z"; // 19:30 in Amsterdam

function withRegion(next, body) {
  setLocalisation(next);
  try {
    body();
  } finally {
    setLocalisation({ region: "nl", chosen: false });
  }
}

test("Netherlands is the default: day-month-year, 24 hours, Monday, metric", () => {
  assert.equal(userDate("2026-12-09"), "09-12-2026");
  assert.equal(userTime(MOMENT), "19:30");
  assert.equal(firstWeekday(), 0);
  assert.equal(weekStartOf("2026-12-09"), "2026-12-07");
  assert.equal(km(12300), "12.30 km".replace(".", localisationDecimal()));
  assert.equal(localisation().region, "nl");
});

function localisationDecimal() {
  // Until a region is chosen the separator follows the language (English in node: a point).
  return number(1.5, 1).charAt(1);
}

test("a chosen Netherlands region uses a decimal comma", () => {
  withRegion({ region: "nl", chosen: true }, () => {
    assert.equal(number(1234.5, 1), "1.234,5");
    assert.equal(km(12300), "12,30 km");
    assert.equal(weight(72.4), "72,4 kg");
    assert.equal(elevation(120), "120 m");
    assert.equal(height(180), "180 cm");
    assert.equal(pace(1000 / 312), "5:12/km");
    assert.equal(speed(7), "25,2 km/h");
  });
});

test("the United States: month/day/year, 12 hours, Sunday, miles, feet, pounds, inches", () => {
  withRegion({ region: "us", chosen: true }, () => {
    assert.equal(userDate("2026-12-09"), "12/09/2026");
    assert.equal(userTime(MOMENT), "7:30 PM");
    assert.equal(userDateTime("2026-12-09T08:05:00Z"), "12/09/2026 9:05 AM");
    assert.equal(dayDateTime(MOMENT), "Wed 12/09/2026 7:30 PM");
    assert.equal(firstWeekday(), 6);
    assert.equal(weekStartOf("2026-12-09"), "2026-12-06");
    assert.equal(weekStartOf("2026-12-06"), "2026-12-06");
    assert.equal(number(1234.5, 1), "1,234.5");
    assert.equal(km(1609.344 * 5), "5.00 mi");
    assert.equal(pace(1609.344 / 502), "8:22/mi");
    assert.equal(speed(7), "15.7 mph");
    assert.equal(elevation(120), "394 ft");
    assert.equal(weight(72.4), "159.6 lb");
    assert.equal(height(180), "71 in");
    assert.deepEqual(valueParts(72.4, "kg"), { text: "159.6", unit: "lb" });
  });
});

test("the United Kingdom: day-month-year and 24 hours, miles on the road, kg and cm", () => {
  withRegion({ region: "uk", chosen: true }, () => {
    assert.equal(userDate("2026-12-09"), "09-12-2026");
    assert.equal(userTime(MOMENT), "19:30");
    assert.equal(firstWeekday(), 0);
    assert.equal(km(1609.344), "1.00 mi");
    assert.equal(weight(72.4), "72.4 kg");
    assert.equal(elevation(120), "120 m");
  });
});

test("Germany/Europe: like the Netherlands", () => {
  withRegion({ region: "de", chosen: true }, () => {
    assert.equal(userDate("2026-12-09"), "09-12-2026");
    assert.equal(number(2.5, 1), "2,5");
    assert.equal(km(5000), "5,00 km");
  });
});

test("a custom part wins over the region, an unknown value does not", () => {
  withRegion({ region: "us", chosen: true, clock: "24", distance: "parsecs" }, () => {
    assert.equal(userTime(MOMENT), "19:30");
    assert.equal(km(1609.344), "1.00 mi");
  });
  assert.deepEqual(regionParts("uk", { temperature: "f" }).temperature, "f");
  assert.equal(regionParts("mars").region, "nl");
});

test("compact distances and strength weights retain their requested precision", () => {
  withRegion({ region: "nl" }, () => {
    assert.equal(km(12500, 1), "12,5 km");
    assert.equal(km(10000, 0), "10 km");
    assert.equal(weight(60, 0), "60 kg");
    assert.equal(weight(62.5, 1), "62,5 kg");
  });
  withRegion({ region: "us" }, () => {
    assert.equal(km(1609.344 * 5, 1), "5.0 mi");
    assert.equal(weight(60, 0), "132 lb");
  });
});

test("absolute temperature and temperature changes use different Fahrenheit conversions", () => {
  withRegion({ region: "nl" }, () => {
    assert.deepEqual(valueParts(36.5, "degC"), { text: "36,5", unit: "°C" });
    assert.deepEqual(valueParts(-0.3, metricUnit("sleep.skin_temp_deviation", "degC")), { text: "-0,3", unit: "°C" });
  });
  withRegion({ region: "us" }, () => {
    assert.deepEqual(valueParts(36.5, metricUnit("body.temperature", "degC")), { text: "97.7", unit: "°F" });
    assert.deepEqual(valueParts(-0.3, metricUnit("sleep.skin_temp_deviation", "degC")), { text: "-0.5", unit: "°F" });
    assert.deepEqual(valueParts(10, "delta_degC"), { text: "18", unit: "°F" });
    assert.deepEqual(valueParts(null, "degC"), { text: "–", unit: "" });
  });
  withRegion({ region: "us", temperature: "c", decimal: "comma" }, () => {
    assert.deepEqual(valueParts(36.5, "degC"), { text: "36,5", unit: "°C" });
  });
});
