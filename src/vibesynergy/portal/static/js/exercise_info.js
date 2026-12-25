// The exercise library in a workout's step list (#300): every exercise is a row that opens
// in place to its explanation (the main cue first, the pictures of the active picture set
// when it has them, how to do it, common mistakes, a lighter and a harder variant, when to
// take care). The closed row shows a symbol for an explanation and one for pictures, so you
// see there is more before you open it. The library is knowledge-base content (exercises-*
// articles); the server reads it and sends the Garmin codes and names an exercise line is
// matched on (query/exercise_library.py), so this file only applies that one rule. The
// library is fetched once, when the first row appears on the page; each row is filled then,
// so it opens at once.
import { get } from "./api.js";
import { esc } from "./format.js";
import { t } from "./i18n.js";

let pending = null;
// Another picture set chosen in Settings: the next card drawn reads the library again.
if (typeof window !== "undefined") window.addEventListener("vibesynergy-exercise-pictures", () => { pending = null; });

// The library in the portal's language, or null when it cannot be read (the next card drawn
// tries again).
export function loadLibrary() {
  if (!pending) {
    pending = get("exercises/library")
      .then((reply) => reply?.data || null)
      .catch(() => null)
      .then((library) => {
        if (!library) pending = null;
        return library;
      });
  }
  return pending;
}

// As exercise_library.normalize: lower case, no accents, single spaces.
export function normalize(text) {
  return String(text ?? "").normalize("NFKD").replace(/\p{M}/gu, "").replace(/\s+/g, " ").trim().toLowerCase();
}

const WORD = /[\p{L}\p{N}]/u;

// As exercise_library.resolve: the Garmin code first, else the name the label starts with
// (the library sends its names longest first).
export function resolveExercise(library, code, label) {
  if (!library) return null;
  const noCode = library.no_code || [];
  if (code && !noCode.includes(code) && library.codes?.[code]) return library.entries[library.codes[code]] || null;
  const text = normalize(label);
  if (!text) return null;
  for (const [name, id] of library.names || []) {
    if (text.startsWith(name) && (text.length === name.length || !WORD.test(text[name.length]))) return library.entries[id] || null;
  }
  return null;
}

// Lucide "book-open" and "image" (ISC licence, as icons/lucide), drawn like ds_icons.iconSvg.
const MARKS = {
  explain: '<path d="M12 7v14"/><path d="M3 18a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h5a4 4 0 0 1 4 4 4 4 0 0 1 4-4h5a1 1 0 0 1 1 1v13a1 1 0 0 1-1 1h-6a3 3 0 0 0-3 3 3 3 0 0 0-3-3z"/>',
  pictures: '<rect width="18" height="18" x="3" y="3" rx="2" ry="2"/><circle cx="9" cy="9" r="2"/><path d="m21 15-3.086-3.086a2 2 0 0 0-2.828 0L6 21"/>',
};

function markHtml(kind, label) {
  return `<span class="exercise-mark" data-mark="${kind}" title="${esc(label)}"><svg class="ds-i" xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">${MARKS[kind]}</svg><span class="visually-hidden">${esc(label)}</span></span>`;
}

// The symbols on a closed row: an explanation, and pictures when the set has them.
export function marksHtml(entry) {
  if (!entry) return "";
  return [markHtml("explain", t("Explanation")), entry.pictures?.length ? markHtml("pictures", t("Pictures")) : ""].join("");
}

const items = (lines, tag) => `<${tag}>${(lines || []).map((line) => `<li>${esc(line)}</li>`).join("")}</${tag}>`;

// An entry's pictures (#300 part 2), from the active picture set or, for an exercise it
// lacks, another installed set, with one credit line: who made them and their set's licence
// (each picture names its own; `set` is the active set, for older replies). In a fixed square,
// so the text does not jump when a picture arrives; served by this server only
// (api/exercises/pictures/...). The address waits in `data-src` until the row opens
// (`showPictures`): a page has dozens of closed rows, and `loading="lazy"` held up the
// drawing of an opening row in Safari.
export function picturesHtml(pictures, set) {
  if (!pictures?.length) return "";
  const frames = pictures.map((p) => `<span class="exercise-picture-frame"><img class="exercise-picture" data-src="api/${esc(p.src)}" alt="${esc(p.alt)}" width="160" height="160"></span>`).join("");
  const credits = [...new Set(pictures.map((p) => p.credit).filter(Boolean))].join("; ");
  const label = t(pictures.length > 1 ? "Pictures: {credit}" : "Picture: {credit}", { credit: credits });
  const name = pictures[0].licence || set?.licence;
  const url = pictures[0].licence ? pictures[0].licence_url : set?.licence_url;
  const licence = name
    ? ` · ${url ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(name)}</a>` : esc(name)}`
    : "";
  return `<figure class="exercise-pictures"><div class="exercise-picture-row" data-count="${pictures.length}">${frames}</div><figcaption class="sub">${esc(label)}${licence}</figcaption></figure>`;
}

// One entry's explanation, advice first: the cue, what it is for, the pictures, the steps,
// then the rest.
export function explanationHtml(entry, set = null) {
  const fact = (label, text) => (text ? `<dt>${esc(label)}</dt><dd>${esc(text)}</dd>` : "");
  return [
    `<p class="exercise-cue"><b>${esc(t("Key point"))}:</b> ${esc(entry.cue)}</p>`,
    entry.summary ? `<p>${esc(entry.summary)}</p>` : "",
    picturesHtml(entry.pictures, set),
    `<p class="exercise-head"><b>${esc(t("How to do it"))}</b></p>`,
    items(entry.steps, "ol"),
    `<p class="exercise-head"><b>${esc(t("Common mistakes"))}</b></p>`,
    items(entry.mistakes, "ul"),
    `<dl class="exercise-facts">${fact(t("Easier"), entry.lighter)}${fact(t("Harder"), entry.harder)}${fact(t("Take care"), entry.careful)}${fact(t("Works"), entry.area)}${fact(t("Equipment"), entry.equipment)}</dl>`,
  ].join("");
}

function showPictures(row) {
  for (const img of row.querySelectorAll("img.exercise-picture[data-src]")) {
    img.src = img.dataset.src;
    img.removeAttribute("data-src");
  }
}

async function fill(row) {
  const body = row.querySelector(":scope > [data-exercise-body]");
  if (!body || body.dataset.filled || body.dataset.filling) return;
  body.dataset.filling = "1";
  body.setAttribute("aria-busy", "true");
  body.innerHTML = `<p class="sub">${esc(t("Loading…"))}</p>`;
  const library = await loadLibrary();
  body.removeAttribute("aria-busy");
  delete body.dataset.filling;
  if (!library) {
    body.innerHTML = `<p class="sub">${esc(t("The explanation could not be loaded. Close and open the row to try again."))}</p>`;
    delete body.dataset.filled;
    return;
  }
  const entry = resolveExercise(library, row.dataset.exerciseCode, row.dataset.exerciseLabel);
  const marks = row.querySelector(":scope > summary [data-exercise-marks]");
  if (marks) marks.innerHTML = marksHtml(entry);
  body.innerHTML = entry ? explanationHtml(entry, library.picture_set) : `<p class="sub">${esc(t("No explanation for this exercise yet."))}</p>`;
  // A picture that does not load leaves no empty box; the credit goes with the last one.
  for (const img of body.querySelectorAll("img.exercise-picture")) {
    img.addEventListener("error", () => {
      const figure = img.closest(".exercise-pictures");
      img.closest(".exercise-picture-frame")?.remove();
      if (figure && !figure.querySelector("img")) figure.remove();
    }, { once: true });
  }
  body.dataset.filled = "1";
  if (row.open) showPictures(row);
}

const bound = new WeakSet();

// Fill every exercise row as soon as it is on the page (its symbols, and its explanation so
// it opens at once): the rows there now, and any drawn later (a sheet, a redraw). Bound once
// per root.
export function fillExercises(root = document) {
  for (const card of root.querySelectorAll(".exercise-info")) fill(card);
}

export function bindExerciseInfo(root = document) {
  if (bound.has(root) || typeof MutationObserver === "undefined") return;
  bound.add(root);
  let queued = false;
  const later = () => {
    if (queued) return;
    queued = true;
    queueMicrotask(() => {
      queued = false;
      fillExercises(root);
    });
  };
  // A row that opens gets its pictures; one whose explanation could not be read tries again.
  root.addEventListener("toggle", (event) => {
    const row = event.target;
    if (!(row instanceof HTMLDetailsElement) || !row.open || !row.classList.contains("exercise-info")) return;
    showPictures(row);
    fill(row);
  }, true);
  new MutationObserver((changes) => {
    if (changes.some((c) => [...c.addedNodes].some((n) => n.nodeType === 1 && (n.matches?.(".exercise-info") || n.querySelector?.(".exercise-info"))))) later();
  }).observe(root, { childList: true, subtree: true });
  later();
}
