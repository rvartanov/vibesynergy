// The card under an answer of the "texts" function (#665): the proposed name and public text,
// what saving them does, and Use this text or Undo. Everything is set as text, never as HTML.
import { get, post } from "./api.js";
import { N, t } from "./i18n.js";

const PLACE = { strava: "Strava", garmin: "Garmin" };
const LABEL = { name: N("Name"), public: N("Your public text") };

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

const flat = (text) => String(text || "").replace(/\s+/g, " ").trim();

// Where the proposal stands against the current texts: "applied" (they are it), "open" (still
// what they were before) or "changed" (something else since).
export function proposalState(result, texts) {
  const same = (given) => Object.entries(given).every(([field, value]) => flat(texts[field]?.text) === flat(value));
  if (same(result.texts)) return "applied";
  return same(result.before) ? "open" : "changed";
}

function places(publish) {
  const names = (publish.destinations || []).map((d) => PLACE[d] || d);
  return names.length ? names.join(` ${t("and")} `) : `Strava ${t("and")} Garmin`;
}

// What the card says and which button it has.
export function cardView(result, data) {
  const state = proposalState(result, data.texts);
  const where = places(data.publish);
  if (state === "changed") return { line: t("These texts changed since this proposal."), action: null };
  if (state === "open") {
    const line = result.saved ? t("Undone.") : data.goes_out ? t("Not saved yet. Using it sends it to {places}.", { places: where }) : t("Not saved yet.");
    return { line, action: "use" };
  }
  const line = data.goes_out
    ? t("Saved. It goes to {places}.", { places: where })
    : data.publish.state === "automatic" && data.publish.texts_synced
      ? t("Saved. It goes out with the next publication.")
      : t("Saved. Nothing is sent.");
  const differs = Object.entries(result.before).some(([field, value]) => flat(value) !== flat(result.texts[field]));
  return { line, action: differs ? "undo" : null };
}

function textBlock(label, value) {
  const box = el("div", "chat-texts-part");
  box.append(el("p", "sub", label), el("p", "chat-text", value || "—"));
  return box;
}

// Under a tap: the whole of what the platforms get, in the order they get it.
function fullNode(data) {
  const box = el("details", "fn-card-part");
  const synced = data.publish.texts_synced;
  box.append(el("summary", null, synced ? t("Everything Strava and Garmin get") : t("What publishing adds")));
  if (synced) {
    box.append(textBlock(t("Name"), data.texts.name.text), textBlock(t("Your public text"), data.texts.public.text));
  } else {
    box.append(el("p", "sub", t("The name and the texts you write here are not sent.")));
  }
  const added = [data.public.insight?.text, ...(data.public.stats || [])].filter(Boolean);
  box.append(textBlock(t("Added by publishing"), added.join("\n")));
  return box;
}

function draw(node, result, data, onDone, message) {
  const view = cardView(result, data);
  const titleId = node.getAttribute("aria-labelledby");
  const head = el("h4", null, t("Name and public text"));
  head.id = titleId;
  node.replaceChildren(head);
  for (const [field, value] of Object.entries(result.texts)) node.append(textBlock(t(LABEL[field]), value));
  const status = el("p", "fn-card-status", message || view.line);
  status.setAttribute("role", "status");
  status.tabIndex = -1;
  node.append(status);
  if (view.action) {
    const button = el("button", view.action === "use" ? "btn primary" : "btn", view.action === "use" ? t("Use this text") : t("Undo"));
    button.type = "button";
    button.addEventListener("click", async () => {
      button.disabled = true;
      status.textContent = t("Saving…");
      try {
        const values = view.action === "use" ? result.texts : result.before;
        const { data: saved } = await post("activity-texts", { id: result.activity_id, ...values });
        // Once saved by hand, going back reads as "Undone".
        result.saved = true;
        draw(node, result, saved, onDone);
        onDone(cardView(result, saved).line);
        node.querySelector(".fn-card-status").focus();
      } catch (error) {
        button.disabled = false;
        status.textContent = t("Not saved: {error}", { error: error.message });
        button.focus();
      }
    });
    const actions = el("p", "actions");
    actions.append(button);
    node.append(actions);
  }
  node.append(fullNode(data));
  const link = el("a", null, t("Earlier versions on the activity page"));
  link.href = `#/activity/${result.activity_id}`;
  const more = el("p", "sub");
  more.append(link);
  node.append(more);
}

let count = 0;

async function cardInto(slot, result, onDone) {
  const node = el("section", "fn-card");
  node.setAttribute("aria-labelledby", `chat-texts-${++count}`);
  try {
    const { data } = await get("activity-texts", { id: result.activity_id });
    draw(node, result, data, onDone);
    slot.replaceChildren(node);
  } catch {
    slot.replaceChildren(el("p", "sub", t("This part could not load right now.")));
  }
}

// Draw the cards in a chat log: the newest proposal per activity is a card, an older one says
// where the newer is.
export async function hydrateTexts(log, { onDone = () => {} } = {}) {
  const slots = [...log.querySelectorAll("[data-chat-texts]")];
  const newest = new Map(slots.map((slot) => [JSON.parse(slot.dataset.chatTexts).activity_id, slot]));
  const drawing = [];
  for (const slot of slots) {
    const result = JSON.parse(slot.dataset.chatTexts);
    if (newest.get(result.activity_id) !== slot) {
      if (slot.dataset.drawn !== "older") {
        slot.dataset.drawn = "older";
        slot.replaceChildren(el("p", "sub", t("A newer proposal is shown further down.")));
      }
    } else if (!slot.dataset.drawn) {
      slot.dataset.drawn = "1";
      drawing.push(cardInto(slot, result, onDone));
    }
  }
  await Promise.all(drawing);
}
