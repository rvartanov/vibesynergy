// What the lab results page and its import from a file share (#219): the names of the listed
// tests, how a result reads, and the fields of one result with their check.
import { esc, exactNumber, numberQuestion, typedNumber } from "./format.js";
import { N, t } from "./i18n.js";

export const CUSTOM = "custom";
const TEST_NAMES = {
  hemoglobin: N("Haemoglobin"),
  hematocrit: N("Haematocrit"),
  leukocytes: N("White blood cells"),
  ferritin: N("Ferritin"),
  vitamin_d: N("Vitamin D"),
  vitamin_b12: N("Vitamin B12"),
  folate: N("Folate"),
  glucose_fasting: N("Fasting glucose"),
  hba1c: N("HbA1c"),
  cholesterol_total: N("Total cholesterol"),
  cholesterol_hdl: N("HDL cholesterol"),
  cholesterol_ldl: N("LDL cholesterol"),
  triglycerides: N("Triglycerides"),
  creatinine: N("Creatinine"),
  egfr: N("eGFR"),
  sodium: N("Sodium"),
  potassium: N("Potassium"),
  magnesium: N("Magnesium"),
  alat: N("ALT"),
  creatine_kinase: N("Creatine kinase"),
  crp: N("CRP"),
  tsh: N("TSH"),
  testosterone: N("Testosterone"),
};

export const testName = (item) => (Object.hasOwn(TEST_NAMES, item.test) ? t(TEST_NAMES[item.test]) : item.name);
// A stored number as a field holds it: the region's decimal sign, no thousands separator.
export const inField = (v) => (v === null || v === undefined ? "" : String(v).replace(".", exactNumber(0.5).includes(",") ? "," : "."));
export const amount = (item) => `${exactNumber(item.value)} ${item.unit}`;

export function rangeText(item) {
  const { ref_low: low, ref_high: high } = item;
  if (low !== null && high !== null) return t("Reference {low}–{high}", { low: exactNumber(low), high: exactNumber(high) });
  if (low !== null) return t("Reference from {low}", { low: exactNumber(low) });
  if (high !== null) return t("Reference up to {high}", { high: exactNumber(high) });
  return t("No reference range");
}

/** The fields of one result; ``prefix`` keeps the ids of two forms on a page apart. */
export function fieldsHtml(prefix, tests, today, { date = true } = {}) {
  const field = (name, label, attrs, extra = "") =>
    `<div class="field${extra}"><label for="${prefix}-${name}">${esc(label)}</label><input class="btn" id="${prefix}-${name}" name="${name}" ${attrs}></div>`;
  const options = tests
    .map((x) => ({ key: x.test, label: testName({ test: x.test, name: x.name }) }))
    .sort((a, b) => a.label.localeCompare(b.label));
  return `${date ? field("date", t("Date"), `type="date" max="${esc(today)}" required`) : ""}
      <div class="field"><label for="${prefix}-test">${esc(t("Test"))}</label><select class="btn" id="${prefix}-test" name="test" required>
        <option value="">${esc(t("Choose a test"))}</option>
        ${options.map((o) => `<option value="${esc(o.key)}">${esc(o.label)}</option>`).join("")}
        <option value="${CUSTOM}">${esc(t("Other test"))}</option></select></div>
      ${field("custom", t("Name of the test"), 'type="text" maxlength="80"', '" hidden data-lab-custom="')}
      ${field("value", t("Value"), 'type="text" inputmode="decimal" autocomplete="off" required')}
      ${field("unit", t("Unit"), 'type="text" maxlength="30" autocomplete="off" required')}
      ${field("ref_low", t("Reference from (optional)"), 'type="text" inputmode="decimal" autocomplete="off"')}
      ${field("ref_high", t("Reference up to (optional)"), 'type="text" inputmode="decimal" autocomplete="off"')}`;
}

/** Put a result in its fields. */
export function fillFields(fields, item) {
  if (fields.date) fields.date.value = item.date || "";
  fields.test.value = item.test;
  fields.custom.value = item.test === CUSTOM ? item.name : "";
  for (const name of ["value", "ref_low", "ref_high"]) fields[name].value = inField(item[name]);
  fields.unit.value = item.unit;
}

/** The name field shows for a test of the athlete's own only. */
export function syncFields(form) {
  form.querySelector("[data-lab-custom]").hidden = form.elements.test.value !== CUSTOM;
}

/** What the fields hold: ``{entry}``, or ``{message, field}`` for what is wrong. */
export function readFields(fields, today) {
  const wrong = (message, field) => ({ message, field });
  const test = fields.test.value === CUSTOM ? fields.custom.value.trim() : fields.test.value;
  if (fields.date && (!fields.date.value || fields.date.value > today)) return wrong(t("Choose a date that is not in the future."), fields.date);
  if (!test) return wrong(t("Choose a test or give its name."), fields.test.value === CUSTOM ? fields.custom : fields.test);
  const numbers = {};
  for (const name of ["value", "ref_low", "ref_high"]) {
    numbers[name] = typedNumber(fields[name].value);
    if (Number.isNaN(numbers[name]) || (name === "value" && numbers[name] === null)) return wrong(numberQuestion(fields[name].value) || t("Enter a number."), fields[name]);
  }
  if (!fields.unit.value.trim()) return wrong(t("Give the unit the lab used."), fields.unit);
  if (numbers.ref_low !== null && numbers.ref_high !== null && numbers.ref_low > numbers.ref_high) return wrong(t("The reference range starts above where it ends."), fields.ref_low);
  return { entry: { ...(fields.date ? { date: fields.date.value } : {}), test, ...numbers, unit: fields.unit.value.trim() } };
}
