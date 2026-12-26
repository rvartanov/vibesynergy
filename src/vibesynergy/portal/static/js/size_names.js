// The places of a girth or skinfold (#955) in words, with their value in the chosen unit.
import { girth, number } from "./format.js";
import { N, t } from "./i18n.js";

export const FOLD = "body.skinfold.";
export const NAMES = {
  "body.girth.waist": N("Waist"),
  "body.girth.thigh": N("Thigh"),
  "body.girth.hip": N("Hip"),
  "body.girth.chest": N("Chest"),
  "body.girth.upper_arm": N("Upper arm"),
  "body.girth.calf": N("Calf"),
  "body.skinfold.triceps": N("Triceps"),
  "body.skinfold.subscapular": N("Below the shoulder blade"),
  "body.skinfold.abdominal": N("Abdomen"),
  "body.skinfold.front_thigh": N("Front of the thigh"),
  "body.skinfold.biceps": N("Biceps"),
  "body.skinfold.iliac_crest": N("Above the hip bone"),
  "body.skinfold.supraspinale": N("Front of the hip bone"),
  "body.skinfold.medial_calf": N("Inside of the calf"),
};
export const isFold = (metric) => metric.startsWith(FOLD);
export const text = (value, unit) => (unit === "mm" ? `${number(value, 1)} mm` : girth(value));
export const amount = (metric, value) => text(value, isFold(metric) ? "mm" : "cm");
export const placeName = (metric) => (isFold(metric) ? t("Skinfold {place}", { place: t(NAMES[metric]).toLowerCase() }) : t(NAMES[metric]));
