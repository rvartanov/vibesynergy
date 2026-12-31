// Zones & thresholds: the texts for where a platform differs from the plan and for the
// outcome of a push (#320). Kept apart from pages/zones.js so they can be tested in Node.
import { esc, metresPerUnit, number, pace, typedNumber } from "./format.js";
import { N, t } from "./i18n.js";

export const METRIC_NAMES = {
  ftp: N("FTP"),
  threshold_power: N("Threshold power"),
  lthr: N("Threshold heart rate (LTHR)"),
  max_hr: N("Maximum heart rate"),
  threshold_pace: N("Threshold pace"),
  css: N("CSS (swim threshold pace)"),
  resting_hr_baseline: N("Resting heart rate"),
  hrv_baseline: N("HRV baseline"),
  hr_zones: N("Heart rate zones"),
  vo2max: N("VO2max"),
};
export const PLATFORMS = { garmin: "Garmin", intervals: "intervals.icu" };
export const PUSH_ERRORS = {
  not_connected: N("not connected. Connect it in Settings → Sources."),
  refused: N("it refused the change. Try again later."),
  not_applied: N("it kept its own value. Change it there yourself."),
  nothing_to_send: N("there was nothing to set for this sport yet."),
  no_sport_settings: N("there are no settings for this sport there yet."),
};

export function clockText(seconds) {
  const s = Math.round(seconds);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

export function valueText(metric, value) {
  if (value === null || value === undefined) return "–";
  if (Array.isArray(value)) return value.map((v) => number(v)).join(" / ");
  if (metric === "threshold_pace") return pace(1000 / value).replace("/", " /");
  if (metric === "css") return `${clockText(value)} ${t("/100 m")}`;
  if (["ftp", "threshold_power"].includes(metric)) return `${number(value)} W`;
  if (metric === "vo2max") return number(value, 1);
  if (metric === "hrv_baseline") return `${number(value)} ms`;
  return `${number(value)} bpm`;
}

// The profile's lactate threshold is shown like the plan's LTHR and threshold pace.
const MISMATCH_UNIT = { profile_lthr: "lthr", profile_pace: "threshold_pace" };

// One line per difference (#320): what the platform holds, what your plan holds.
export function mismatchLine(x) {
  const platform = PLATFORMS[x.platform] || x.platform;
  const have = valueText(MISMATCH_UNIT[x.metric] || x.metric, x.platform_value);
  const want = valueText(MISMATCH_UNIT[x.metric] || x.metric, x.plan_value);
  if (x.metric === "hr_zones") {
    return t("{platform} has heart rate zones {have} bpm, your plan {want} bpm", { platform, have, want });
  }
  if (x.metric === "power_zones") return t("{platform} has other running power zones than your plan", { platform });
  if (x.metric === "hr_default") return t("{platform}'s general heart rate zones differ from running", { platform });
  if (x.metric === "auto_detect") return t("{platform} still detects your thresholds automatically; turn it off", { platform });
  if (x.metric === "profile_lthr") {
    return t("The lactate threshold heart rate in your {platform} profile is {have}, your plan {want}", { platform, have, want });
  }
  if (x.metric === "profile_pace") {
    return t("The lactate threshold pace in your {platform} profile is {have}, your plan {want}", { platform, have, want });
  }
  const metric = t(METRIC_NAMES[x.metric] || x.metric);
  return t("{platform} has {metric} {have}, your plan {want}", { platform, metric, have, want });
}

// What a push could not set, by the part it checked (threshold_push's not_applied).
const PUSH_PARTS = {
  lthr: N("threshold heart rate (LTHR)"),
  max_hr: N("maximum heart rate"),
  hr_zones: N("heart rate zones"),
  hr_default: N("general heart rate zones"),
  ftp: N("FTP"),
  threshold_power: N("threshold power"),
  power_zones: N("running power zones"),
  css: N("CSS"),
  threshold_pace: N("threshold pace"),
  lactate_lthr: N("lactate threshold heart rate in the profile"),
  lactate_pace: N("lactate threshold pace in the profile"),
  auto_detect: N("automatic threshold detection"),
};

export function resultsText(results) {
  if (!results.length) return "";
  return esc(results.map((r) => {
    const name = PLATFORMS[r.platform] || r.platform;
    if (r.ok) return t("{platform}: done.", { platform: name });
    if (r.error === "not_applied" && (r.not_applied || []).length) {
      const parts = r.not_applied.map((p) => t(PUSH_PARTS[p] || p)).join(", ");
      return t("{platform}: not taken over: {parts}. It kept its own value; change it there yourself.", { platform: name, parts });
    }
    return t("{platform}: not changed, {reason}", { platform: name, reason: t(PUSH_ERRORS[r.error] || PUSH_ERRORS.refused) });
  }).join(" "));
}

// Parsing the edit form: pace and CSS as m:ss, the rest as a number.
export function parseValue(metric, text) {
  const raw = String(text ?? "").trim();
  if (!raw) return null;
  if (["threshold_pace", "css"].includes(metric)) {
    const match = raw.match(/^(\d{1,2}):(\d{2})$/);
    if (!match) return null;
    const seconds = Number(match[1]) * 60 + Number(match[2]);
    return metric === "threshold_pace" ? seconds * 1000 / metresPerUnit() : seconds;
  }
  const value = typedNumber(raw, { min: 20, max: 3000 });
  return Number.isFinite(value) ? value : null;
}

export const HINTS = {
  threshold_pace: N("Minutes and seconds per {unit}, for example 5:30."),
  css: N("Minutes and seconds per 100 m, for example 2:30."),
};
export const ENTER_NUMBER = N("Enter a number.");
export const UNITS = { ftp: "W", threshold_power: "W", lthr: "bpm", max_hr: "bpm", css: N("/100 m") };
