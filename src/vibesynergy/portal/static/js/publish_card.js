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
  if (data.state !== "ready" || data.preview_version !== offer.preview_version) {
    return { line: t("This text changed since the question. Ask your AI coach to show it again."), text: null };
  }
  return { line: t("This is the text that will be published:"), text: data.description };
}

async function draw(slot) {
  const offer = JSON.parse(slot.dataset.chatPublish);
  const node = el("section", "fn-card");
  try {
    const { data } = await get("activity-publication-preview", { id: offer.id, destination: offer.destination, lang: offer.language });
    const view = publishView(offer, data);
    node.append(el("p", null, view.line));
    if (view.text !== null) {
      const text = el("pre", "publication-description", view.text);
      text.tabIndex = 0;
      text.setAttribute("role", "region");
      text.setAttribute("aria-label", t("Full description to publish"));
      node.append(text);
    }
  } catch {
    node.append(el("p", null, t("The text to publish could not load right now. Look at it on the activity page before you say yes.")));
  }
  const link = el("a", null, t("Open the activity"));
  link.href = `#/activity/${offer.id}`;
  const more = el("p", "sub");
  more.append(link);
  node.append(more);
  slot.replaceChildren(node);
}

/** Only the newest message's offers count: after a next message its yes is over. */
export async function hydratePublish(log) {
  const last = [...log.querySelectorAll(".chat-msg")].at(-1);
  const drawing = [];
  for (const slot of log.querySelectorAll("[data-chat-publish]")) {
    if (!last?.contains(slot)) slot.replaceChildren();
    else if (!slot.dataset.drawn) {
      slot.dataset.drawn = "1";
      drawing.push(draw(slot));
    }
  }
  await Promise.all(drawing);
}
