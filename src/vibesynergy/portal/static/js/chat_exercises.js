// The drawings of exercises under an answer of the AI coach (#1046): one row per exercise,
// its name with small drawings; a tap opens the explanation of the exercise library, one at a time.
import { explanationHtml, loadLibrary } from "./exercise_info.js";
import { esc } from "./format.js";
import { t } from "./i18n.js";

let lists = 0;

/** One exercise: closed its name and drawings, open the whole explanation. */
export function exerciseRowHtml(entry, set, group) {
  const drawings = (entry.pictures || [])
    .map((p) => `<img src="api/${esc(p.src)}" alt="" width="56" height="56" loading="lazy" decoding="async">`)
    .join("");
  return `<details class="collapsible chat-exercise" name="${group}"><summary><b>${esc(entry.name)}</b><span class="chat-exercise-drawings">${drawings}</span></summary>
    <div class="chat-exercise-body">${explanationHtml(entry, set)}</div></details>`;
}

/** Who made the drawings in view, once under the list, with the licence of their set. */
export function creditHtml(entries) {
  const pictures = entries.flatMap((entry) => entry.pictures || []);
  if (!pictures.length) return "";
  const names = [...new Set(pictures.map((p) => p.credit).filter(Boolean))].join("; ");
  const licences = [...new Map(pictures.filter((p) => p.licence).map((p) => [p.licence, p.licence_url])).entries()]
    .map(([name, url]) => (url ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(name)}</a>` : esc(name)));
  return `<p class="sub">${[esc(t("Pictures: {credit}", { credit: names })), ...licences].join(" · ")}</p>`;
}

export async function hydrateExercises(log) {
  const slots = [...log.querySelectorAll("[data-chat-exercises]:not([data-seen])")];
  for (const slot of slots) slot.dataset.seen = "";
  const library = await loadLibrary();
  for (const slot of slots) {
    if (!library) {
      delete slot.dataset.seen; // the next message tries again
      slot.innerHTML = `<p class="sub">${esc(t("The drawings could not load."))}</p>`;
      continue;
    }
    const group = `chat-exercises-${++lists}`;
    const entries = JSON.parse(slot.dataset.chatExercises).ids.map((id) => library.entries[id]).filter(Boolean);
    slot.innerHTML = entries.map((entry) => exerciseRowHtml(entry, library.picture_set, group)).join("") + creditHtml(entries);
    // A drawing that does not load leaves no broken picture; the name stays.
    for (const img of slot.querySelectorAll("img")) img.addEventListener("error", () => (img.closest(".exercise-picture-frame") || img).remove(), { once: true });
  }
}
