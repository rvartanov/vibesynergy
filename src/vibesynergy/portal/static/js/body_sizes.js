// Girths and skinfolds (#955) on Health → Body: one closed row with the latest girth. Open: a
// chart of the chosen place, each place with its latest value and the change since the time
// before, the skinfolds as one sum in mm (never a body fat percentage), and behind a button
// every time of measuring with Edit and Delete. One form adds and edits, with an explicit
// Save; quick add uses the same fields. Nothing here judges a value.
import { get, post } from "./api.js";
import { mount, series, token, tooltipBase } from "./charts.js";
import { dropForm, keepForms, markClean } from "./dirty_forms.js";
import { cmPerGirthUnit, esc, exactNumber, fromInput, girth, inputText, inputUnit, isNum, number, parseDecimal, shortDate, shortDay } from "./format.js";
import { N, t } from "./i18n.js";

const KEEP = "body-sizes";
const FORM = "body-sizes-form";
const SUM = "sum";
const FOLD = "body.skinfold.";
const NAMES = {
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
const isFold = (metric) => metric.startsWith(FOLD);
const text = (value, unit) => (unit === "mm" ? `${number(value, 1)} mm` : girth(value));
const amount = (metric, value) => text(value, isFold(metric) ? "mm" : "cm");
const placeName = (metric) => (isFold(metric) ? t("Skinfold {place}", { place: t(NAMES[metric]).toLowerCase() }) : t(NAMES[metric]));
const fieldId = (prefix, metric) => `${prefix}-${metric.split(".").slice(1).join("-")}`;

/** What was measured in one entry: "Waist 84.0 cm · Skinfolds: triceps 9.0 mm; abdomen 12.0 mm". */
export function sizesText(values) {
  const all = Object.entries(values);
  const girths = all.filter(([metric]) => !isFold(metric)).map(([metric, value]) => `${t(NAMES[metric])} ${amount(metric, value)}`);
  const folds = all.filter(([metric]) => isFold(metric)).map(([metric, value]) => `${t(NAMES[metric]).toLowerCase()} ${amount(metric, value)}`);
  return [...girths, ...(folds.length ? [t("Skinfolds: {list}", { list: folds.join("; ") })] : [])].join(" · ");
}

// The fields --------------------------------------------------------------------------

/** A field per place. The usual places and those measured before are in sight, the others
 * behind "Other places"; the value of the time before is the example in the field. */
export function sizeFieldsHtml(sizes, prefix) {
  const before = {};
  for (const entry of sizes.entries) Object.assign(before, entry.values);
  const field = ({ metric }) => {
    const id = fieldId(prefix, metric);
    const last = before[metric];
    const example = !isNum(last) ? "" : isFold(metric) ? number(last, 1) : inputText("height", last);
    return `<label class="quick-row" for="${id}"><span class="item-k">${esc(t(NAMES[metric]))}</span><input class="item-chip" id="${id}" name="${metric}" inputmode="decimal" autocomplete="off" maxlength="7" placeholder="${esc(example)}"></label>`;
  };
  const group = (title, hint, places) => {
    const shown = places.filter((s) => s.usual || isNum(before[s.metric]));
    const others = places.filter((s) => !shown.includes(s));
    return `<fieldset class="sizes-group"><legend>${esc(title)}</legend><p class="sub">${esc(hint)}</p>
      ${shown.map(field).join("")}
      ${others.length ? `<details class="sizes-others"><summary>${esc(t("Other places"))}</summary>${others.map(field).join("")}</details>` : ""}</fieldset>`;
  };
  const known = sizes.entries.length > 0;
  return `${group(t("Girth ({unit})", { unit: inputUnit("height") }), known ? t("Fill in only what you measure. Grey is your time before.") : t("Fill in only what you measure."), sizes.sites.filter((s) => !isFold(s.metric)))}
    ${group(t("Skinfolds (mm)"), t("With a skinfold caliper, best by the same person every time."), sizes.sites.filter((s) => isFold(s.metric)))}
    <p class="sub">${esc(t("Measure at the same place and on the same side every time."))}</p>`;
}

/** The filled-in places in cm and mm; `original` keeps a value that was not changed exact.
 * Throws with the words for the person when a field is no number or all are empty. */
export function readSizeFields(form, sizes, original = {}) {
  const values = {};
  for (const { metric, limits } of sizes.sites) {
    const input = form.elements[metric];
    const value = isFold(metric) ? parseDecimal(input.value) : fromInput("height", input.value, original[metric] ?? null);
    if (value === null) continue;
    if (!isNum(value) || value < limits[0] || value > limits[1]) {
      const others = input.closest("details");
      if (others) others.open = true;
      input.focus();
      const [low, high] = limits.map((v) => amount(metric, v));
      throw new Error(t("{place}: fill in a number from {low} to {high}.", { place: placeName(metric), low, high }));
    }
    values[metric] = value;
  }
  if (!Object.keys(values).length) throw new Error(t("Fill in at least one place."));
  return values;
}

// The row on Body ---------------------------------------------------------------------

export function sizesSummary({ latest }) {
  const first = latest.places.find((p) => !isFold(p.metric));
  if (first) return `${t(NAMES[first.metric])} ${amount(first.metric, first.value)} · ${shortDate(first.date)}`;
  const sum = latest.skinfold_sum;
  if (sum) return `${sumName(sum)} ${text(sum.value, "mm")} · ${shortDate(sum.date)}`;
  return t("Nothing measured yet");
}

const sumName = (sum) => (sum.places.length === 1 ? placeName(sum.places[0]) : t("Skinfolds, sum of {n}", { n: sum.places.length }));

// The buttons work once mountSizes has loaded the form; until then a tap would be lost.
export function sizesPanelHtml() {
  return `<div data-sizes-list></div>
    <form class="quick-form sizes-form" id="${FORM}" data-keep novalidate hidden></form>
    <p class="actions" data-sizes-actions><button class="btn primary" type="button" data-sizes-add disabled>${esc(t("Add measurement"))}</button>
      <button class="btn" type="button" data-sizes-all aria-expanded="false" aria-controls="sizes-entries" disabled>${esc(t("All measurements"))}</button></p>
    <p role="status" aria-live="polite" data-sizes-status></p>
    <ul class="lab-entries" id="sizes-entries" data-sizes-entries hidden></ul>`;
}

// What a line of the list and its chart show: the girths, then the sum of the skinfolds.
function lines({ latest, entries }) {
  const out = latest.places
    .filter((p) => !isFold(p.metric))
    .map((p) => ({
      ...p,
      key: p.metric,
      name: t(NAMES[p.metric]),
      points: entries.filter((e) => p.metric in e.values).map((e) => [e.date, e.values[p.metric]]),
    }));
  const sum = latest.skinfold_sum;
  if (sum) {
    // Only times with the same places: a sum of three is no drop from a sum of four.
    const same = entries.filter((e) => e.skinfold_places === sum.places.length && sum.places.every((m) => m in e.values));
    out.push({ ...sum, key: SUM, name: sumName(sum), points: same.map((e) => [e.date, e.skinfold_sum]) });
  }
  return out;
}

function changeText(line) {
  if (!isNum(line.change)) return shortDate(line.date);
  const change = line.unit === "mm" ? line.change : line.change / cmPerGirthUnit();
  if (!change) return t("unchanged since {date}", { date: shortDate(line.since) });
  return t("{change} since {date}", { change: `${change > 0 ? "+" : ""}${number(change, 1)}`, date: shortDate(line.since) });
}

function drawChart(el, line) {
  const muted = token("muted");
  const color = series(1);
  const shown = (v) => (line.unit === "mm" ? v : v / cmPerGirthUnit());
  mount(el, {
    grid: { left: 8, right: 16, top: 12, bottom: 8, containLabel: true },
    xAxis: { type: "time", axisLabel: { color: muted, hideOverlap: true, formatter: (v) => shortDate(new Date(v).toISOString()) }, splitLine: { show: false } },
    yAxis: { type: "value", scale: true, splitNumber: 3, axisLabel: { color: muted, formatter: (v) => number(v, Number.isInteger(v) ? 0 : 1) }, splitLine: { lineStyle: { color: token("grid") } } },
    tooltip: {
      ...tooltipBase(),
      trigger: "item",
      formatter: ({ dataIndex }) => `${esc(shortDay(line.points[dataIndex][0]))}<br><b>${esc(text(line.points[dataIndex][1], line.unit))}</b>`,
    },
    series: [{ type: "line", data: line.points.map(([day, v]) => [Date.parse(day), shown(v)]), symbolSize: 8, symbol: "circle", lineStyle: { width: 2, color }, itemStyle: { color } }],
  });
}

function entryHtml(entry) {
  const day = shortDay(entry.date);
  return `<li class="lab-entry" data-sizes-entry="${esc(entry.id)}"><p><b>${esc(day)}</b></p><p>${esc(sizesText(entry.values))}</p>
    <p class="actions"><button class="btn small" type="button" data-sizes-edit aria-label="${esc(t("Edit {what}", { what: day }))}">${esc(t("Edit"))}</button>
      <button class="btn small" type="button" data-sizes-delete data-what="${esc(day)}" aria-label="${esc(t("Delete {what}", { what: day }))}">${esc(t("Delete"))}</button></p></li>`;
}

/** Bring the row to life. `details`: the row; `view`: the page; `today`; `stale()`. */
export async function mountSizes(details, { view, sizes: first, today, stale }) {
  const { dayChip } = await import("./calendar_item.js");
  if (stale()) return;
  let sizes = first;
  let chosen = null;
  let undo = null;
  const find = (name) => details.querySelector(`[data-sizes-${name}]`);
  const form = details.querySelector("form");
  const [list, actions, add, all, status, entries] = ["list", "actions", "add", "all", "status", "entries"].map(find);

  const showChart = () => {
    const el = list.querySelector(".chart");
    const line = lines(sizes).find((l) => l.key === chosen);
    if (el && line && details.open) {
      el.setAttribute("aria-label", t("{name} over time", { name: line.name }));
      drawChart(el, line);
    }
  };

  const draw = () => {
    const rows = lines(sizes);
    if (!rows.some((l) => l.key === chosen)) chosen = rows[0]?.key ?? null;
    const line = rows.find((l) => l.key === chosen);
    const some = sizes.entries.length > 0;
    list.innerHTML = some
      ? `${line.points.length > 1 ? '<div class="chart sizes-chart" role="img"></div>' : `<p class="sub">${esc(t("A second measurement of the same place draws the chart."))}</p>`}
        <ul class="sizes-lines">${rows
          .map((l) => `<li><button type="button" data-sizes-line="${esc(l.key)}" aria-pressed="${l.key === chosen}"><b>${esc(l.name)}</b><span>${esc(text(l.value, l.unit))} <span class="sub">${esc(changeText(l))}</span></span></button></li>`)
          .join("")}</ul>
        ${rows.length > 1 ? `<p class="sub">${esc(t("Tap a line for its chart."))}</p>` : ""}`
      : `<p class="sub">${esc(t("Useful next to your weight: you see whether your girth changes while your weight stays the same."))}</p>`;
    all.hidden = !some;
    if (!some) {
      entries.hidden = true;
      all.setAttribute("aria-expanded", "false");
    }
    entries.innerHTML = [...sizes.entries].reverse().map(entryHtml).join("");
    details.querySelector("summary [data-summary]").textContent = sizesSummary(sizes);
    showChart();
  };

  const refresh = async () => {
    const next = await get("body", { period: "last_7d" });
    if (stale()) return false;
    sizes = next.data.sizes;
    draw();
    return true;
  };

  const say = (message, takeBack = null) => {
    undo = takeBack;
    status.innerHTML = `${esc(message)}${undo ? ` <button class="btn small" type="button" data-sizes-undo>${esc(t("Undo"))}</button>` : ""}`;
  };

  const error = (message) => {
    const el = form.querySelector("[data-sizes-error]");
    el.textContent = message;
    el.hidden = !message;
  };

  const drawForm = (entry) => {
    form.innerHTML = `<h3 class="quick-sub">${esc(entry ? t("Change measurement") : t("Add measurement"))}</h3>
      <input type="hidden" name="entry" value="${esc(entry?.id || "")}">
      <div class="quick-row"><span class="item-k">${esc(t("Date"))}</span>${dayChip("date", entry?.date || today, t("Date"))}</div>
      ${sizeFieldsHtml(sizes, "sizes")}
      <p class="notice error" role="alert" data-sizes-error hidden></p>
      <div class="actions"><button class="btn primary" type="submit">${esc(t("Save"))}</button>
        <button class="btn" type="button" data-sizes-cancel>${esc(t("Cancel"))}</button></div>`;
    for (const [metric, value] of Object.entries(entry?.values || {})) {
      form.elements[metric].value = isFold(metric) ? exactNumber(value) : inputText("height", value);
    }
  };

  const showForm = (on) => {
    form.hidden = !on;
    for (const el of [list, actions]) el.hidden = on;
    if (on) entries.hidden = true;
    else {
      entries.hidden = all.getAttribute("aria-expanded") !== "true";
      showChart();
    }
  };

  const open = (entry = null) => {
    say("");
    drawForm(entry);
    showForm(true);
    form.elements[entry ? Object.keys(entry.values)[0] : sizes.sites[0].metric].focus();
  };

  const close = () => {
    dropForm(KEEP, FORM);
    markClean(FORM);
    showForm(false);
  };

  // The date in words and the heading follow the fields, also when kept input is put back.
  const follow = () => {
    form.querySelector("h3").textContent = form.elements.entry.value ? t("Change measurement") : t("Add measurement");
    form.querySelector('[data-day-shown="date"]').textContent = form.elements.date.value ? shortDay(form.elements.date.value) : "";
  };
  form.addEventListener("input", follow);
  form.addEventListener("change", follow);

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    error("");
    let body;
    try {
      const date = form.elements.date.value;
      if (!date) throw new Error(t("Choose a date."));
      const editing = sizes.entries.find((e) => e.id === form.elements.entry.value);
      body = { date, time: editing?.time || null, values: readSizeFields(form, sizes, editing?.values) };
      if (editing) body.id = editing.id;
    } catch (problem) {
      error(problem.message);
      return;
    }
    const button = form.querySelector("[type=submit]");
    button.disabled = true;
    try {
      const saved = (await post("manual/sizes", body)).data;
      close(); // also when the page was left: what is saved is never offered back
      if (stale() || !(await refresh())) return;
      say(t("Saved."), saved.before ? () => post("manual/sizes", saved.before) : () => post("manual/sizes/remove", { id: saved.id }));
      add.focus();
    } catch (failure) {
      error(t(failure.message || "Could not save."));
    } finally {
      button.disabled = false;
    }
  });

  details.addEventListener("click", async (event) => {
    const button = event.target.closest("button");
    if (!button) return;
    if (button === add) open();
    else if (button === all) {
      const on = all.getAttribute("aria-expanded") !== "true";
      all.setAttribute("aria-expanded", String(on));
      entries.hidden = !on;
    } else if (button.dataset.sizesLine) {
      chosen = button.dataset.sizesLine;
      draw();
      list.querySelector(`[data-sizes-line="${CSS.escape(chosen)}"]`).focus();
    } else if (button.matches("[data-sizes-cancel]")) {
      close();
      add.focus();
    } else if (button.matches("[data-sizes-edit]")) {
      open(sizes.entries.find((e) => e.id === button.closest("[data-sizes-entry]").dataset.sizesEntry));
    } else if (button.matches("[data-sizes-delete]")) {
      // Delete asks once, on the button itself.
      if (!button.dataset.sure) {
        button.dataset.sure = "1";
        button.textContent = t("Really delete?");
        button.setAttribute("aria-label", `${t("Really delete?")} ${button.dataset.what}`);
        return;
      }
      await act(button, async () => {
        const { before } = (await post("manual/sizes/remove", { id: button.closest("[data-sizes-entry]").dataset.sizesEntry })).data;
        if (!(await refresh())) return;
        const { id: _, ...again } = before;
        say(t("Deleted."), () => post("manual/sizes", again));
        find("undo").focus();
      });
    } else if (button.matches("[data-sizes-undo]") && undo) {
      await act(button, async () => {
        await undo();
        if (!(await refresh())) return;
        say(t("Undone."));
        add.focus();
      });
    }
  });

  async function act(button, run) {
    button.disabled = true;
    try {
      await run();
    } catch (failure) {
      button.disabled = false;
      say(t(failure.message || "Could not save."));
    }
  }

  // Quick add over this page saved something: show it, and leave a form that is open alone.
  const changed = () => {
    if (!details.isConnected) window.removeEventListener("vibesynergy-diary-changed", changed);
    else refresh().catch(() => {});
  };
  window.addEventListener("vibesynergy-diary-changed", changed);

  details.addEventListener("toggle", showChart);
  draw();
  drawForm(null);
  add.disabled = all.disabled = false;
  keepForms(view, KEEP, {
    reveal: () => {
      details.open = true;
      showForm(true);
    },
  });
}
