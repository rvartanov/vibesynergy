// Lab results → From a file (#219, docs/design/lab-results.md): choose a file, check every
// result read from it, then Save. The file is read here, in the browser, and never uploaded;
// only the results the athlete leaves ticked are sent. What is being checked is kept for this
// tab until Save or Cancel, so leaving the app loses nothing; the file and its name are not.
import { post } from "./api.js";
import { dropUnsaved, fillForm, keepUnsaved, markDirty, snapshotOf, storedUnsaved } from "./dirty_forms.js";
import { esc, exactNumber, shortDay } from "./format.js";
import { t } from "./i18n.js";
import { decodeText, markStored, readCsv, readPages } from "./lab_file.js";
import { isPdf, pdfWords } from "./lab_pdf.js";
import { amount, CUSTOM, fieldsHtml, fillFields, rangeText, readFields, syncFields, testName } from "./lab_result.js";

const KEEP = "lab-import";
const MAX_BYTES = 20 * 1024 * 1024; // far above any lab report; a wrong file must not hang the page

/** ``state`` is the page's own (results, tests, today); ``onSaved`` gets the stored results. */
export function labImport(host, { state, onSaved, onClose }) {
  // {items, shared, partial}: ``shared`` when one date holds for all results in the file,
  // ``partial`` when it holds a table that was not read.
  let work = null;

  const keep = () => {
    keepUnsaved(KEEP, work);
    markDirty(KEEP);
  };
  const close = () => {
    dropUnsaved(KEEP);
    work = null;
    host.innerHTML = "";
  };

  const cardHtml = (title, body) => `<section class="card lab-import" aria-labelledby="lab-import-title">
    <h2 id="lab-import-title" tabindex="-1">${esc(title)}</h2>${body}</section>`;
  const cancelHtml = () => `<button class="btn" type="button" data-import-cancel>${esc(t("Cancel"))}</button>`;

  const open = (error = "") => {
    if (work) {
      host.querySelector("h2")?.focus();
      return;
    }
    host.innerHTML = cardHtml(
      t("Results from a file"),
      `<p>${esc(t("Choose the PDF or CSV file of your lab or patient portal. You check everything before it is saved."))}</p>
      <p class="sub">${esc(t("The file stays on this device and does not go to an AI service."))}</p>
      ${error ? `<p class="notice error" role="alert">${esc(error)}</p>` : ""}
      <p class="actions"><button class="btn primary" type="button" data-import-choose>${esc(t("Choose a file"))}</button>${cancelHtml()}
      <input type="file" accept=".pdf,.csv,.txt,application/pdf,text/csv,text/plain" hidden aria-label="${esc(t("Choose a file"))}"></p>`,
    );
    host.querySelector("[data-import-choose]").focus();
  };

  const PROBLEMS = {
    columns: () => t("No results found in this file. It needs a column with the test and a column with the value."),
    empty: () => t("There are no results in this file."),
    scan: () => t("This PDF has no text, so it is probably a scan. Add the results by hand."),
    locked: () => t("This PDF is locked with a password. Save a copy without the password and choose that one."),
  };

  const read = async (file) => {
    if (file.size > MAX_BYTES) return open(t("This file is too large for a lab report."));
    let found;
    try {
      const bytes = new Uint8Array(await file.arrayBuffer());
      const today = { today: state.today };
      found = isPdf(bytes) ? readPages(await pdfWords(bytes), today) : readCsv(decodeText(bytes), today);
    } catch (error) {
      if (error?.name === "PasswordException") return open(PROBLEMS.locked());
      return open(t("This file could not be read. Try another file, or add the results by hand."));
    }
    if (!host.isConnected) return;
    if (found.problem) return open(PROBLEMS[found.problem]());
    work = { shared: found.shared, partial: found.partial, items: found.items.map((item) => ({ ...item, picked: true })) };
    keep();
    review();
    host.querySelector("h2").focus();
  };

  // Per item: ``ready``, ``open`` (something to fill in) or ``blocked``, with what to say.
  const statuses = () => {
    const stored = markStored(work.items, state.results);
    return work.items.map((item, i) => {
      if (item.problem === "inexact") return { kind: "blocked", text: t("Not an exact number, so it can't be stored yet.") };
      if (stored[i]) return { kind: "blocked", text: t("Already there.") };
      if (item.problem === "unreadable") return { kind: "open", text: t("The value is not clear. Fill it in yourself.") };
      if (item.problem === "unit") return { kind: "open", text: t("The unit is not clear. Fill it in yourself.") };
      if (item.problem === "name") return { kind: "open", text: t("The name of the test is not clear. Check it.") };
      if (!item.date && !work.shared) return { kind: "open", text: t("The date is not clear. Fill it in yourself.") };
      const notes = [item.unclear ? t("Reference not clear: {text}", { text: item.unclear }) : rangeText(item)];
      if (item.test === CUSTOM) notes.push(t("Not in the list, added as a test of your own"));
      const last = state.results.filter((r) => r.test === item.test && (item.test !== CUSTOM || r.name.toLowerCase() === item.name.toLowerCase())).at(-1);
      if (last && last.unit !== item.unit) notes.push(t("Other unit than your last result ({unit})", { unit: last.unit }));
      return { kind: "ready", text: notes.join(" · ") };
    });
  };
  const chosen = (all = statuses()) => work.items.filter((item, i) => all[i].kind === "ready" && item.picked);

  function rowHtml(item, i, status) {
    const name = testName(item);
    const shown = item.problem === "unreadable" || item.problem === "inexact" ? `${item.shown || "?"} ${item.unit}`.trim() : item.unit ? amount(item) : exactNumber(item.value);
    const day = !work.shared && item.date ? `${shortDay(item.date)} · ` : "";
    // The lab's own name, when the listed test is called something else here.
    const own = item.name.toLowerCase() === name.toLowerCase() ? "" : ` · ${t("In the file: {name}", { name: item.name })}`;
    const ready = status.kind === "ready";
    const action = status.kind === "open" ? t("Fill in") : t("Edit");
    const edit =
      status.kind === "blocked" || item.draft
        ? ""
        : `<p class="actions"><button class="btn small" type="button" data-import-edit aria-label="${esc(`${action}: ${name}`)}">${esc(action)}</button></p>`;
    const form = item.draft
      ? `<form class="lab-form" novalidate>${fieldsHtml(`lab-import-${i}`, state.tests, state.today, { date: !work.shared })}
        <p class="notice error wide" role="alert" data-import-row-error hidden></p>
        <div class="actions wide"><button class="btn primary" type="submit">${esc(t("Use this result"))}</button><button class="btn" type="button" data-import-row-cancel>${esc(t("Cancel"))}</button></div></form>`
      : "";
    return `<li class="lab-entry" data-import-row="${i}">
      <label class="lab-pick"><input type="checkbox" ${ready && item.picked ? "checked" : ""} ${ready ? "" : "disabled"} aria-describedby="lab-import-note-${i}"><span>${esc(name)}</span> <b>${esc(shown)}</b></label>
      <p class="sub" id="lab-import-note-${i}">${esc(day + status.text + own)}</p>${edit}${form}</li>`;
  }

  const count = (all) => {
    const n = chosen(all).length;
    const button = host.querySelector("[data-import-save]");
    button.textContent = n === 1 ? t("Save 1 result") : t("Save {n} results", { n });
    button.disabled = n === 0;
  };

  const drawRows = () => {
    const all = statuses();
    host.querySelector("[data-import-rows]").innerHTML = work.items.map((item, i) => rowHtml(item, i, all[i])).join("");
    for (const row of host.querySelectorAll("[data-import-row]")) {
      const form = row.querySelector("form");
      if (!form) continue;
      fillForm(form, work.items[row.dataset.importRow].draft);
      syncFields(form);
    }
    count(all);
  };

  const review = () => {
    const n = work.items.length;
    host.innerHTML = cardHtml(
      n === 1 ? t("Check 1 result") : t("Check {n} results", { n }),
      `${work.partial ? `<p class="notice">${esc(t("Part of this file could not be read. Compare the list with your report."))}</p>` : ""}${work.shared ? `<div class="field"><label for="lab-import-date">${esc(t("Date of the test"))}</label><input class="btn" id="lab-import-date" type="date" max="${esc(state.today)}" value="${esc(work.items[0].date || "")}" required></div>` : ""}
      <ul class="lab-entries" data-import-rows></ul>
      <p class="sub">${esc(t("Your AI coach weighs values outside the reference range, as when you add them by hand."))}</p>
      <p class="notice error" role="alert" data-import-error hidden></p>
      <p class="actions"><button class="btn primary" type="button" data-import-save></button>${cancelHtml()}</p>`,
    );
    drawRows();
  };

  const rowOf = (el) => {
    const row = el.closest("[data-import-row]");
    return row ? { row, item: work.items[row.dataset.importRow], again: `[data-import-row="${row.dataset.importRow}"]` } : null;
  };

  const save = async (button) => {
    const error = host.querySelector("[data-import-error]");
    const fail = (message, field) => {
      error.textContent = message;
      error.hidden = false;
      field?.focus();
    };
    error.hidden = true;
    const date = host.querySelector("#lab-import-date");
    if (date && (!date.value || date.value > state.today)) return fail(t("Choose a date that is not in the future."), date);
    const typing = host.querySelector("[data-import-row] form");
    if (typing) return fail(t("Finish the result you are changing first."), typing.querySelector("input:not([type=hidden]), select"));
    const results = chosen().map((item) => ({
      date: item.date,
      test: item.test === CUSTOM ? item.name : item.test,
      value: item.value,
      unit: item.unit,
      ref_low: item.ref_low,
      ref_high: item.ref_high,
    }));
    button.disabled = true;
    try {
      const saved = (await post("lab-results/import", { results })).data.results;
      close();
      await onSaved(saved);
    } catch (failure) {
      button.disabled = false;
      fail(failure.message);
    }
  };

  host.addEventListener("click", (event) => {
    const button = event.target.closest("button");
    if (!button) return;
    if (button.matches("[data-import-choose]")) host.querySelector("input[type=file]").click();
    else if (button.matches("[data-import-cancel]")) {
      close();
      onClose();
    } else if (button.matches("[data-import-save]")) save(button);
    else if (button.matches("[data-import-edit]")) {
      const { item, again } = rowOf(button);
      // Fill an empty form once to know what its fields hold, then keep that as the draft.
      const form = document.createElement("form");
      form.innerHTML = fieldsHtml("lab-import-new", state.tests, state.today, { date: !work.shared });
      fillFields(form.elements, item);
      item.draft = snapshotOf(form);
      keep();
      drawRows();
      const first = item.problem === "unit" ? "unit" : item.problem === "name" ? (item.test === CUSTOM ? "custom" : "test") : item.problem || item.date || work.shared ? "value" : "date";
      host.querySelector(`${again} form`).elements[first].focus();
    } else if (button.matches("[data-import-row-cancel]")) {
      const { item, again } = rowOf(button);
      delete item.draft;
      keep();
      drawRows();
      host.querySelector(`${again} [data-import-edit]`)?.focus();
    }
  });

  host.addEventListener("submit", (event) => {
    event.preventDefault();
    const { row, item, again } = rowOf(event.target);
    const { entry, message, field } = readFields(event.target.elements, state.today);
    if (!entry) {
      const error = row.querySelector("[data-import-row-error]");
      error.textContent = message;
      error.hidden = false;
      field.focus();
      return;
    }
    const listed = state.tests.some((x) => x.test === entry.test);
    Object.assign(item, entry, { test: listed ? entry.test : CUSTOM, name: listed ? item.name : entry.test, problem: null, unclear: null, picked: true });
    delete item.draft;
    keep();
    drawRows();
    (host.querySelector(`${again} [data-import-edit]`) || host.querySelector("h2")).focus();
  });

  const typed = (event) => {
    const form = event.target.closest("form");
    if (!form || !work) return;
    syncFields(form);
    rowOf(form).item.draft = snapshotOf(form);
    keep();
  };
  host.addEventListener("input", typed);
  host.addEventListener("change", (event) => {
    const el = event.target;
    if (el.type === "file") {
      const file = el.files[0];
      if (file) read(file);
    } else if (el.id === "lab-import-date") {
      for (const item of work.items) item.date = el.value || null;
      keep();
      drawRows();
    } else if (el.type === "checkbox") {
      rowOf(el).item.picked = el.checked;
      keep();
      count();
    } else typed(event);
  });

  return {
    open: () => open(),
    // Back after a reload: the check goes on where it was.
    restore: () => {
      const kept = storedUnsaved(KEEP);
      if (!kept?.items?.length) return;
      work = kept;
      markDirty(KEEP);
      review();
    },
  };
}
