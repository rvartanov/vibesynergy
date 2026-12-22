// Health → Lab results (#219, docs/design/lab-results.md): one closed row per test with the
// latest value, its date, a small trend and a quiet icon when that value is outside its
// range (those rows come first). A row opens the history: a chart with the latest reference
// range as a band, and every result with Edit and Delete. One form adds and edits, with an
// explicit Save; what is typed is kept for this tab and offered back after a reload.
// Health data: the page is the owner's only, never part of a share link.
import { summarySpan } from "../accordion.js";
import { get, post } from "../api.js";
import { mount, rangeColour, series, token, tooltipBase } from "../charts.js";
import { dropForm, keepForms, markClean } from "../dirty_forms.js";
import { iconSvg } from "../ds_icons.js";
import { esc, exactNumber, parseDecimal, shortDate, shortDay } from "../format.js";
import { N, t } from "../i18n.js";

const KEEP = "lab";
const FORM = "lab-result";
const CUSTOM = "custom";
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

const testName = (item) => (Object.hasOwn(TEST_NAMES, item.test) ? t(TEST_NAMES[item.test]) : item.name);
const groupKey = (item) => (item.test === CUSTOM ? `${CUSTOM}:${item.name.toLowerCase()}` : item.test);
// A stored number as a field holds it: the region's decimal sign, no thousands separator.
const inField = (v) => (v === null || v === undefined ? "" : String(v).replace(".", exactNumber(0.5).includes(",") ? "," : "."));
const amount = (item) => `${exactNumber(item.value)} ${item.unit}`;

function rangeText(item) {
  const { ref_low: low, ref_high: high } = item;
  if (low !== null && high !== null) return t("Reference {low}–{high}", { low: exactNumber(low), high: exactNumber(high) });
  if (low !== null) return t("Reference from {low}", { low: exactNumber(low) });
  if (high !== null) return t("Reference up to {high}", { high: exactNumber(high) });
  return t("No reference range");
}

function outsideIcon(item) {
  if (!item.outside) return "";
  const name = item.outside === "low" ? t("Below the reference range") : t("Above the reference range");
  return `<span class="lab-outside" role="img" aria-label="${esc(name)}" title="${esc(name)}">${iconSvg("triangle-alert", { size: 18 })}</span>`;
}

// The small trend in a closed row; decoration only, the values are in the row when open.
function spark(rows) {
  if (rows.length < 2) return "";
  const times = rows.map((r) => Date.parse(r.date));
  const values = rows.map((r) => r.value);
  const [t0, t1] = [times[0], times[times.length - 1]];
  const [min, max] = [Math.min(...values), Math.max(...values)];
  const points = rows
    .map((r, i) => {
      const x = t1 > t0 ? 2 + ((times[i] - t0) / (t1 - t0)) * 76 : 2 + (i / (rows.length - 1)) * 76;
      const y = max > min ? 22 - ((r.value - min) / (max - min)) * 20 : 12;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
  return `<svg class="lab-spark" viewBox="0 0 80 24" width="80" height="24" aria-hidden="true"><polyline points="${points}" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/></svg>`;
}

// Tests whose latest value is outside its range first, then by name. Results come oldest first.
function grouped(results) {
  const groups = new Map();
  for (const item of results) {
    const key = groupKey(item);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(item);
  }
  return [...groups]
    .map(([key, rows]) => ({ key, rows, latest: rows[rows.length - 1] }))
    .sort((a, b) => Boolean(b.latest.outside) - Boolean(a.latest.outside) || testName(a.latest).localeCompare(testName(b.latest)));
}

function entryHtml(item) {
  const what = `${testName(item)}, ${shortDay(item.date)}`;
  return `<li class="lab-entry" data-lab-entry="${esc(item.id)}">
    <p class="lab-head"><span>${esc(shortDay(item.date))}</span> <b>${esc(amount(item))}</b>${outsideIcon(item)}</p>
    <p class="sub">${esc(rangeText(item))}</p>
    ${item.note ? `<p>${esc(item.note)}</p>` : ""}
    <p class="actions"><button class="btn small" type="button" data-lab-edit aria-label="${esc(t("Edit {what}", { what }))}">${esc(t("Edit"))}</button>
      <button class="btn small" type="button" data-lab-delete data-what="${esc(what)}" aria-label="${esc(t("Delete {what}", { what }))}">${esc(t("Delete"))}</button></p>
  </li>`;
}

function rowHtml({ key, rows, latest }, open) {
  const name = testName(latest);
  return `<li><details class="collapsible gear-row" name="lab-tests" data-lab-row="${esc(key)}"${open ? " open" : ""}>
    <summary><span class="gear-what"><span class="lab-head"><span class="gear-name">${esc(name)}</span>${outsideIcon(latest)}${spark(rows)}</span>${summarySpan(`${amount(latest)} · ${shortDate(latest.date)}`)}</span></summary>
    <div class="gear-panel">
      ${rows.length > 1 ? `<div class="chart" data-lab-chart role="img" aria-label="${esc(t("{test} over time", { test: name }))}"></div>` : ""}
      ${rows.length > 1 && (latest.ref_low !== null || latest.ref_high !== null) ? `<p class="sub">${esc(t("Shaded band: the reference range of the latest result."))}</p>` : ""}
      <ul class="lab-entries">${[...rows].reverse().map(entryHtml).join("")}</ul>
    </div>
  </details></li>`;
}

function chart(el, rows) {
  const latest = rows[rows.length - 1];
  const { ref_low: low, ref_high: high } = latest;
  const all = [...rows.map((r) => r.value), low, high].filter((v) => v !== null);
  const [min, max] = [Math.min(...all), Math.max(...all)];
  const pad = (max - min || Math.abs(max) || 1) * 0.1;
  const axis = [min - pad, max + pad].map((v) => Number(v.toPrecision(4)));
  const muted = token("muted");
  mount(el, {
    grid: { left: 8, right: 16, top: 12, bottom: 8, containLabel: true },
    xAxis: { type: "time", axisLabel: { color: muted, hideOverlap: true, formatter: (v) => shortDate(new Date(v).toISOString()) }, splitLine: { show: false } },
    yAxis: { type: "value", min: axis[0], max: axis[1], axisLabel: { color: muted, showMinLabel: false, showMaxLabel: false, formatter: (v) => exactNumber(v) }, splitLine: { lineStyle: { color: token("grid") } } },
    tooltip: {
      ...tooltipBase(),
      trigger: "item",
      formatter: ({ dataIndex }) => `${esc(shortDay(rows[dataIndex].date))}<br><b>${esc(amount(rows[dataIndex]))}</b><br>${esc(rangeText(rows[dataIndex]))}`,
    },
    series: [
      {
        type: "line",
        // Outside its own range: a triangle in the warning colour, never colour alone.
        data: rows.map((r) => ({
          value: [Date.parse(r.date), r.value],
          symbol: r.outside ? "triangle" : "circle",
          symbolSize: r.outside ? 12 : 8,
          itemStyle: { color: r.outside ? rangeColour("warning") : series(1) },
        })),
        lineStyle: { width: 2, color: series(1) },
        markArea:
          low === null && high === null
            ? undefined
            : { silent: true, itemStyle: { color: rangeColour("good"), opacity: 0.15 }, data: [[{ yAxis: low ?? axis[0] }, { yAxis: high ?? axis[1] }]] },
      },
    ],
  });
}

function formHtml(tests, today) {
  const field = (name, label, attrs, extra = "") =>
    `<div class="field${extra}"><label for="lab-${name}">${esc(label)}</label><input class="btn" id="lab-${name}" name="${name}" ${attrs}></div>`;
  const options = tests
    .map((x) => ({ key: x.test, label: testName({ test: x.test, name: x.name }) }))
    .sort((a, b) => a.label.localeCompare(b.label));
  return `<section class="card" aria-labelledby="lab-form-title" data-lab-form-card hidden>
    <h2 id="lab-form-title" data-lab-form-title></h2>
    <form class="lab-form" id="${FORM}" data-keep novalidate>
      <input type="hidden" name="id">
      ${field("date", t("Date"), `type="date" max="${esc(today)}" required`)}
      <div class="field"><label for="lab-test">${esc(t("Test"))}</label><select class="btn" id="lab-test" name="test" required>
        <option value="">${esc(t("Choose a test"))}</option>
        ${options.map((o) => `<option value="${esc(o.key)}">${esc(o.label)}</option>`).join("")}
        <option value="${CUSTOM}">${esc(t("Other test"))}</option></select></div>
      ${field("custom", t("Name of the test"), 'type="text" maxlength="80"', '" hidden data-lab-custom="')}
      ${field("value", t("Value"), 'type="text" inputmode="decimal" autocomplete="off" required')}
      ${field("unit", t("Unit"), 'type="text" maxlength="30" autocomplete="off" required')}
      ${field("ref_low", t("Reference from (optional)"), 'type="text" inputmode="decimal" autocomplete="off"')}
      ${field("ref_high", t("Reference up to (optional)"), 'type="text" inputmode="decimal" autocomplete="off"')}
      <div class="field wide"><label for="lab-note">${esc(t("Note (optional)"))}</label><textarea class="btn" id="lab-note" name="note" rows="2" maxlength="2000"></textarea></div>
      <p class="notice error wide" role="alert" data-lab-error hidden></p>
      <div class="actions wide"><button class="btn primary" type="submit">${esc(t("Save"))}</button>
        <button class="btn" type="button" data-lab-cancel>${esc(t("Cancel"))}</button></div>
    </form>
  </section>`;
}

export async function render(view, { stale }) {
  document.title = `${t("Lab results")} · ${t("Health")} · VibeSynergy`;
  const reply = await get("lab-results");
  if (stale()) return;
  const state = { ...reply.data };
  view.innerHTML = `<div class="page-head"><div><h1>${esc(t("Lab results"))}</h1></div></div>
    <p class="actions"><button class="btn primary" type="button" data-lab-add>${esc(t("Add result"))}</button></p>
    ${formHtml(state.tests, state.today)}
    <p role="status" aria-live="polite" data-lab-status></p>
    <h2 class="visually-hidden">${esc(t("Results per test"))}</h2>
    <div data-lab-list></div>`;
  const list = view.querySelector("[data-lab-list]");
  const card = view.querySelector("[data-lab-form-card]");
  const form = card.querySelector("form");
  const status = view.querySelector("[data-lab-status]");
  const addButton = view.querySelector("[data-lab-add]");
  const error = form.querySelector("[data-lab-error]");
  const fields = form.elements;
  // Unit and range the form filled in itself; typed ones are never overwritten.
  const filled = {};

  const draw = (openKey = null) => {
    // One row open at a time: the one asked for, else the one that was open.
    const open = openKey || list.querySelector("[data-lab-row][open]")?.dataset.labRow;
    const groups = grouped(state.results);
    list.innerHTML = groups.length
      ? `<ul class="plain gear-list">${groups.map((g) => rowHtml(g, g.key === open)).join("")}</ul>`
      : `<p class="empty">${esc(t("No lab results yet."))}</p>`;
    // A chart is drawn when its row first opens (it has no width before).
    for (const details of list.querySelectorAll("[data-lab-row]")) {
      const drawChart = () => {
        const el = details.querySelector("[data-lab-chart]");
        if (!details.open || !el || details.dataset.drawn) return;
        details.dataset.drawn = "1";
        chart(el, groups.find((g) => g.key === details.dataset.labRow).rows);
      };
      details.addEventListener("toggle", drawChart);
      drawChart();
    }
  };

  const refresh = async (openKey) => {
    const next = await get("lab-results");
    if (stale()) return false;
    Object.assign(state, next.data);
    draw(openKey);
    return true;
  };

  const sync = () => {
    form.querySelector("[data-lab-custom]").hidden = fields.test.value !== CUSTOM;
    card.querySelector("[data-lab-form-title]").textContent = fields.id.value ? t("Change result") : t("New result");
  };

  // Empty the form; what was kept for after a reload stays until Save or Cancel.
  const reset = () => {
    markClean(FORM);
    form.reset();
    fields.id.value = "";
    error.hidden = true;
    card.hidden = true;
  };

  const close = () => {
    dropForm(KEEP, FORM);
    reset();
  };

  const openForm = (item = null) => {
    reset();
    card.hidden = false;
    if (item) {
      fields.id.value = item.id;
      fields.date.value = item.date;
      fields.test.value = item.test;
      fields.custom.value = item.test === CUSTOM ? item.name : "";
      for (const name of ["value", "ref_low", "ref_high"]) fields[name].value = inField(item[name]);
      fields.unit.value = item.unit;
      fields.note.value = item.note || "";
    } else {
      fields.date.value = state.today;
    }
    sync();
    (item ? fields.value : fields.test).focus();
  };

  const prefill = () => {
    if (fields.id.value) return;
    const test = fields.test.value;
    const custom = fields.custom.value.trim().toLowerCase();
    const last = state.results.filter((r) => r.test === test && (test !== CUSTOM || r.name.toLowerCase() === custom)).at(-1);
    const usual = state.tests.find((x) => x.test === test)?.unit;
    const next = { unit: last?.unit ?? usual ?? "", ref_low: inField(last?.ref_low), ref_high: inField(last?.ref_high) };
    for (const [name, value] of Object.entries(next)) {
      if (fields[name].value && fields[name].value !== filled[name]) continue;
      fields[name].value = value;
      filled[name] = value;
    }
  };

  form.addEventListener("input", sync);
  fields.test.addEventListener("change", prefill);
  fields.custom.addEventListener("change", prefill);
  addButton.addEventListener("click", () => openForm());
  form.querySelector("[data-lab-cancel]").addEventListener("click", () => {
    close();
    addButton.focus();
  });

  const fail = (message, field) => {
    error.textContent = message;
    error.hidden = false;
    field?.focus();
  };

  // What Save sends, or null after saying what is wrong.
  const entry = () => {
    const test = fields.test.value === CUSTOM ? fields.custom.value.trim() : fields.test.value;
    if (!fields.date.value || fields.date.value > state.today) return fail(t("Choose a date that is not in the future."), fields.date);
    if (!test) return fail(t("Choose a test or give its name."), fields.test.value === CUSTOM ? fields.custom : fields.test);
    const numbers = {};
    for (const name of ["value", "ref_low", "ref_high"]) {
      numbers[name] = parseDecimal(fields[name].value);
      if (Number.isNaN(numbers[name]) || (name === "value" && numbers[name] === null)) return fail(t("Enter a number, without a thousands separator."), fields[name]);
    }
    if (!fields.unit.value.trim()) return fail(t("Give the unit the lab used."), fields.unit);
    if (numbers.ref_low !== null && numbers.ref_high !== null && numbers.ref_low > numbers.ref_high) return fail(t("The reference range starts above where it ends."), fields.ref_low);
    return { date: fields.date.value, test, ...numbers, unit: fields.unit.value.trim(), note: fields.note.value.trim() || null };
  };

  // A saved or deleted result, with one Undo next to the message.
  const say = (message, id) => {
    status.innerHTML = `${esc(message)}${id ? ` <button class="btn small" type="button" data-lab-undo="${esc(id)}">${esc(t("Undo"))}</button>` : ""}`;
  };

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    error.hidden = true;
    const body = entry();
    if (!body) return;
    status.textContent = "";
    const id = fields.id.value;
    const button = form.querySelector("[type=submit]");
    button.disabled = true;
    try {
      const saved = (await post(id ? `lab-results/${encodeURIComponent(id)}` : "lab-results", body)).data;
      if (stale()) return;
      close();
      const key = groupKey(saved);
      if (!(await refresh(key))) return;
      if (saved.already_stored) say(t("This result was already there."));
      else say(t("Saved."), saved.id);
      list.querySelector(`[data-lab-row="${CSS.escape(key)}"] > summary`)?.focus();
    } catch (failure) {
      fail(failure.message);
    } finally {
      button.disabled = false;
    }
  });

  list.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-lab-edit], [data-lab-delete]");
    if (!button) return;
    const id = button.closest("[data-lab-entry]").dataset.labEntry;
    if (button.matches("[data-lab-edit]")) {
      openForm(state.results.find((r) => r.id === id));
      return;
    }
    // Delete asks once, on the button itself.
    if (!button.dataset.sure) {
      button.dataset.sure = "1";
      button.textContent = t("Really delete?");
      button.setAttribute("aria-label", `${t("Really delete?")} ${button.dataset.what}`);
      return;
    }
    button.disabled = true;
    try {
      await post(`lab-results/${encodeURIComponent(id)}/delete`);
      if (fields.id.value === id) close();
      if (!(await refresh())) return;
      say(t("Deleted."), id);
      status.querySelector("button").focus();
    } catch (failure) {
      button.disabled = false;
      say(failure.message);
    }
  });

  status.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-lab-undo]");
    if (!button) return;
    button.disabled = true;
    try {
      const id = button.dataset.labUndo;
      await post(`lab-results/${encodeURIComponent(id)}/undo`);
      // Only the form of the result taken back closes; other typed input stays.
      if (fields.id.value === id) close();
      if (!(await refresh())) return;
      say(t("Undone."));
      addButton.focus();
    } catch (failure) {
      say(failure.message);
    }
  });

  draw();
  keepForms(card.parentElement, KEEP, {
    reveal: () => {
      card.hidden = false;
      sync();
    },
  });
}
