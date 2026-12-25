// The start page's recovery summary line.
import { hoursMinutes, isNum, number } from "./format.js";
import { N, t } from "./i18n.js";

export const RECOVERY_ROWS = [
  ["hrv.night_avg", N("HRV"), "ms"],
  ["sleep.duration", N("Sleep"), "s"],
  ["hr.resting", N("Resting heart rate"), "bpm"],
];

// The summary follows today's advice (the verdict): one sign off that the advice does not act
// on (resting heart rate alone) is worth watching, not a reason to ease off (#37).
export function recoverySummaryText(off, total, level) {
  if (!off) return t("You look recovered as usual.");
  const vars = { n: number(off), total: number(total) };
  const signs = off === 1 ? t("1 of {total} signs is off your usual.", vars) : t("{n} of {total} signs are off your usual.", vars);
  const easier = level === "amber" || level === "red";
  return `${signs} ${easier ? t("Take it a little easier.") : t("Keep an eye on it; on its own it doesn't change today's advice.")}`;
}

// One sign against your own usual: its words, and `warning` when it is off the wrong way.
export function recoveryMeaning(metric, block) {
  const rounded = (value) => Math.round(value * 10) / 10;
  const value = rounded(block.value);
  const known = isNum(block.baseline_std);
  const low = known ? rounded(block.baseline_mean - block.baseline_std) : null;
  const high = known ? rounded(block.baseline_mean + block.baseline_std) : null;
  const below = known && value < low;
  const above = known && value > high;
  if (metric === "sleep.duration") {
    const time = hoursMinutes(block.value);
    if (below) return { tone: "warning", text: t("short ({time})", { time }) };
    if (above) return { tone: "", text: t("long ({time})", { time }) };
    return { tone: "", text: t("normal") };
  }
  if (metric === "hr.resting") {
    if (above) return { tone: "warning", text: t("higher than usual") };
    if (below) return { tone: "", text: t("lower than usual") };
    return { tone: "", text: t("normal") };
  }
  if (below) return { tone: "warning", text: t("below your usual") };
  if (above) return { tone: "", text: t("above your usual") };
  return { tone: "", text: t("normal") };
}
