// Under an answer that asks whether an activity may be published (#995): the exact text, read
// from the server and not retold by the AI coach, because a yes in the chat publishes it.
import { get } from "./api.js";
import { t } from "./i18n.js";

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

/** What to show for an offer and the preview of now: the text, or why a yes does nothing. */
export function publishView(offer, data) {
  if (data.already_published) return { line: t("Already published."), text: null };
  if (data.state !== "ready" || data.preview_version !== offer.preview_version || (data.along?.version ?? null) !== (offer.along ?? null)) {
    return { line: t("This text changed since the question. Ask your AI coach to show it again."), text: null };
  }
  return { line: t("This is the text that will be published:"), text: data.description, along: data.along?.texts || null };
}

const PLACE = { strava: "Strava", garmin: "Garmin" };

/** What the text sync sends in the same go, for under the text to publish. */
export function alongParts(along) {
  if (along?.unknown) return [el("p", null, t("Your own name, text and gear may go along too. That could not be checked right now."))];
  const parts = [];
  for (const [field, line] of [["name", t("This name goes along to every place:")], ["public", t("This text of yours goes along to every place:")]]) {
    if (along?.texts?.[field] === undefined) continue;
    const own = el("pre", "publication-description", along.texts[field] || t("(empty)"));
    own.tabIndex = 0;
    own.setAttribute("role", "region");
    own.setAttribute("aria-label", line);
    parts.push(el("p", null, line), own);
  }
  for (const [place, names] of Object.entries(along?.gear || {})) {
    parts.push(el("p", null, names.length
      ? t("This gear goes along to {place}: {gear}", { place: PLACE[place] || place, gear: names.join(", ") })
      : t("The gear is taken off on {place}.", { place: PLACE[place] || place })));
  }
  return parts;
}

async function draw(log, slot) {
  const offer = JSON.parse(slot.dataset.chatPublish);
  const node = el("section", "fn-card");
  try {
    const { data } = await get("activity-publication-preview", { id: offer.id, destination: offer.destination, lang: offer.language, along: true });
    const view = publishView(offer, data);
    node.append(el("p", null, view.line));
    if (view.text !== null) {
      const text = el("pre", "publication-description", view.text);
      text.tabIndex = 0;
      text.setAttribute("role", "region");
      text.setAttribute("aria-label", t("Full description to publish"));
      node.append(text);
    }
    // With the text sync his own name and text go to the platforms in the same go.
    node.append(...alongParts({ texts: view.along }));
  } catch {
    node.append(el("p", null, t("The text to publish could not load right now. Look at it on the activity page before you say yes.")));
  }
  const link = el("a", null, t("Open the activity"));
  link.href = `#/activity/${offer.id}`;
  const more = el("p", "sub");
  more.append(link);
  node.append(more);
  if (isLast(log, slot)) slot.replaceChildren(node); // he may have written on meanwhile
}

const isLast = (log, slot) => Boolean([...log.querySelectorAll(".chat-msg")].at(-1)?.contains(slot));

const YES_COUNTS_MS = 12 * 3600 * 1000; // as chat_publish.HOURS: later a yes publishes nothing

/** Whether a finished answer's offers can still get their yes: no preview is read otherwise. */
export function offerOpen(message, now = Date.now()) {
  return message.role !== "user" && message.status === "done" && now - Date.parse(message.updated_at) < YES_COUNTS_MS;
}

/** Only the newest message's offers count: after a next message its yes is over. */
export async function hydratePublish(log) {
  const drawing = [];
  for (const slot of log.querySelectorAll("[data-chat-publish]")) {
    if (!isLast(log, slot)) slot.replaceChildren();
    else if (!slot.dataset.drawn) {
      slot.dataset.drawn = "1";
      drawing.push(draw(log, slot));
    }
  }
  await Promise.all(drawing);
}
