// The exercise library in a workout's step list (#300): every exercise row is a collapsed
// details row that opens in place to its explanation (the main cue first, the pictures of
// the active picture set when it has them, how to do it, common mistakes, a lighter and a
// harder variant, when to take care). The library is
// knowledge-base content (exercises-* articles); the server reads it and sends the Garmin
// codes and names an exercise line is matched on (query/exercise_library.py), so this file
// only applies that one rule. The library is fetched once, on the first row opened.
import { get } from "./api.js";
import { esc } from "./format.js";
import { t } from "./i18n.js";

let pending = null;
// Another picture set chosen in Settings: the next row opened reads the library again.
if (typeof window !== "undefined") window.addEventListener("vibesynergy-exercise-pictures", () => { pending = null; });

// The library in the portal's language, or null when it cannot be read (a later open tries
// again).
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

const items = (lines, tag) => `<${tag}>${(lines || []).map((line) => `<li>${esc(line)}</li>`).join("")}</${tag}>`;

// An entry's pictures (#300 part 2), from the active picture set or, for an exercise it
// lacks, another installed set, with one credit line: who made them and their set's licence
// (each picture names its own; `set` is the active set, for older replies). Lazy-loaded in a
// fixed square, so the text does not jump when a picture arrives; served by this server
// only (api/exercises/pictures/...).
export function picturesHtml(pictures, set) {
  if (!pictures?.length) return "";
  const frames = pictures.map((p) => `<span class="exercise-picture-frame"><img class="exercise-picture" src="api/${esc(p.src)}" alt="${esc(p.alt)}" width="160" height="160" loading="lazy" decoding="async"></span>`).join("");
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

async function fill(details) {
  const body = details.querySelector(":scope > [data-exercise-body]");
  if (!body || body.dataset.filled) return;
  body.setAttribute("aria-busy", "true");
  body.innerHTML = `<p class="sub">${esc(t("Loading…"))}</p>`;
  const library = await loadLibrary();
  body.removeAttribute("aria-busy");
  if (!library) {
    body.innerHTML = `<p class="sub">${esc(t("The explanation could not be loaded. Close and open the row to try again."))}</p>`;
    return;
  }
  const entry = resolveExercise(library, details.dataset.exerciseCode, details.dataset.exerciseLabel);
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
}

const bound = new WeakSet();

// Fill a row the first time it opens. Bound once per root; toggle does not bubble, so the
// listener captures.
export function bindExerciseInfo(root = document) {
  if (bound.has(root)) return;
  bound.add(root);
  root.addEventListener("toggle", (event) => {
    const details = event.target;
    if (details instanceof HTMLDetailsElement && details.open && details.classList.contains("exercise-info")) fill(details);
  }, true);
}
