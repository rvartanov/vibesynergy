// RPE and Feel for one completed activity, on the start page and the activity page.
// RPE 1-10 and Feel 1 (Strong) to 5 (Weak) as chips. Garmin's value shows until you choose
// your own, which saves at once and wins; Clear brings Garmin's back. Without either, a
// suggestion from heart rate, length and plan is a marked chip: one tap confirms it.
import { post } from "./api.js";
import { esc, sourceName } from "./format.js";
import { N, t } from "./i18n.js";

const RPE = [
  N("Nothing at all"),
  N("Very easy"),
  N("Easy"),
  N("Comfortable"),
  N("Slightly challenging"),
  N("Difficult"),
  N("Hard"),
  N("Very hard"),
  N("Extremely hard"),
  N("Max effort"),
];
const FEEL = [N("Strong"), N("Good"), N("Normal"), N("Poor"), N("Weak")];
const FIELDS = [
  ["rpe", N("Effort (RPE)"), RPE],
  ["feel", N("Feel"), FEEL],
];

function label(field, value) {
  const names = field === "rpe" ? RPE : FEEL;
  return t(names[value - 1] || "");
}

// The word for an RPE (1-10) or Feel (1-5) value, in the UI language.
export function effortLabel(field, value) {
  return label(field, value);
}

function sourceText(source) {
  return source === "vibesynergy" ? "VibeSynergy" : sourceName(source);
}

// Why a value is suggested, in one short phrase (#463).
function basisText(basis) {
  const list = basis || [];
  if (list.includes("plan")) return t("your heart rate and the plan");
  if (list.includes("duration")) return t("your heart rate and the session length");
  return t("your heart rate");
}

function fieldHtml(key, field, name, names, entry) {
  const id = `effort-${key}-${field}`;
  if (entry.value != null && !entry.editable) {
    return `<div class="effort-field"><span class="effort-name">${esc(t(name))}</span>
      <span title="${esc(sourceText(entry.source))}"><b>${esc(String(entry.value))}</b> · ${esc(label(field, entry.value))}</span></div>`;
  }
  const own = entry.source === "vibesynergy" ? entry.value : null;
  const garmin = entry.source === "garmin" ? entry.value : (entry.others || []).find((o) => o.source === "garmin")?.value;
  const suggested = entry.suggested?.value ?? null;
  const state = { own: own ?? null, garmin: garmin ?? null, suggested, basis: basisText(entry.suggested?.basis) };
  // One round chip per value, a native radio inside: arrow keys move through them, a tap
  // saves. The value of the watch is checked until you choose; a suggestion is a chip that
  // is marked, not checked: nothing is stored until you tap it.
  const chips = names
    .map((text, index) => {
      const value = index + 1;
      const word = t(text);
      const shown = field === "rpe" ? String(value) : word;
      return `<label class="effort-chip" data-value="${value}"><input type="radio" name="${esc(id)}" value="${value}" aria-label="${esc(`${value} · ${word}`)}">
        <span class="effort-chip-text">${esc(shown)}</span><span class="effort-mark" aria-hidden="true">✦</span></label>`;
    })
    .join("");
  return `<div class="effort-field" data-effort-field="${field}" data-effort-state="${esc(JSON.stringify(state))}" role="radiogroup" aria-labelledby="${esc(id)}-name" aria-describedby="${esc(id)}-note">
    <span class="effort-name" id="${esc(id)}-name">${esc(t(name))}</span>
    <div class="effort-chips">${chips}</div>
    <p class="sub effort-note" id="${esc(id)}-note"></p>
    <button type="button" class="btn effort-clear" data-effort-clear hidden>${esc(t("Clear"))}</button></div>`;
}

// Mark the chips from the state: checked = your value, else the watch's; a suggestion is
// marked only while nothing is chosen.
function paint(group, field) {
  const state = JSON.parse(group.dataset.effortState);
  const chosen = state.own ?? state.garmin;
  const suggested = chosen == null ? state.suggested : null;
  for (const chip of group.querySelectorAll(".effort-chip")) {
    const value = Number(chip.dataset.value);
    const input = chip.querySelector("input");
    input.checked = chosen === value;
    chip.classList.toggle("is-suggested", suggested === value);
    chip.querySelector(".effort-mark").hidden = suggested !== value;
    // The mark is a quiet icon; its accessible name is on the radio itself.
    const base = `${value} · ${label(field, value)}`;
    input.setAttribute("aria-label", suggested === value ? `${base}, ${t("suggested")}` : base);
  }
  const note = group.querySelector(".effort-note");
  if (chosen != null) {
    const origin = state.own != null ? "" : ` · ${t("from your watch")}`;
    note.textContent = `${chosen} · ${label(field, chosen)}${origin}`;
  } else if (suggested != null) {
    note.textContent = t("Suggested: {value} · {label}, from {why}. Tap to confirm.", {
      value: suggested,
      label: label(field, suggested),
      why: state.basis,
    });
  } else {
    note.textContent = "";
  }
  note.hidden = !note.textContent;
  group.querySelector("[data-effort-clear]").hidden = state.own == null;
}

// key: a unique, id-safe suffix for this activity on the page.
export function effortHtml(effort, key, { readOnly = false } = {}) {
  if (!effort) return "";
  const fields = FIELDS.map(([field, name, names]) => {
    const entry = effort[field] || {};
    if (readOnly && entry.value == null) return "";
    if (readOnly) return fieldHtml(key, field, name, names, { ...entry, editable: false });
    return fieldHtml(key, field, name, names, entry);
  }).join("");
  if (!fields) return "";
  return `<div class="effort" role="group" aria-label="${esc(t("How it went"))}">${fields}
    <p class="sub" data-effort-status role="status" aria-live="polite"></p></div>`;
}

// host contains effortHtml(); id is the activity id ("garmin:123"). A tap on a chip saves at
// once and a suggestion becomes your entry only then. Chips are marked in place (no redraw,
// so focus stays), and saves run one after another so the last choice is the one that stays.
export function bindEffort(host, id) {
  let queue = Promise.resolve();
  const save = (group, field, value) => {
    const state = JSON.parse(group.dataset.effortState);
    const before = state.own;
    state.own = value;
    group.dataset.effortState = JSON.stringify(state);
    paint(group, field);
    queue = queue.then(async () => {
      const status = host.querySelector("[data-effort-status]");
      try {
        await post("activity-effort", { id, fields: [field], [field]: value });
        if (!host.isConnected || !status) return;
        status.classList.remove("error-text");
        status.textContent = t("Saved.");
      } catch (error) {
        state.own = before;
        group.dataset.effortState = JSON.stringify(state);
        paint(group, field);
        if (!status) return;
        status.textContent = t("Not saved: {error}", { error: error.message });
        status.classList.add("error-text");
      }
    });
  };
  for (const group of host.querySelectorAll("[data-effort-field]")) {
    const field = group.dataset.effortField;
    paint(group, field);
    group.addEventListener("change", (event) => {
      if (event.target.matches('input[type="radio"]')) save(group, field, Number(event.target.value));
    });
    group.querySelector("[data-effort-clear]").addEventListener("click", () => save(group, field, null));
  }
}
