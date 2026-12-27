// A part of the app in the window of a connected AI app (#1056, MCP Apps). The AI app draws
// this page in a closed frame without a login: the part comes from the tool's answer, its data
// through the AI app's own connection (vibesynergy_show_data), and the drawing from the same
// components as the pages and the chat. It only shows; a link opens the app itself.
const PROTOCOL = "2026-01-26";
// <address>/static/v/<version>/js/ai_frame.js
const HOME = import.meta.url.replace(/\/static\/.*$/, "");

// In a closed frame every touch of the browser's storage fails; what the pages keep there
// lasts as long as the frame. Before the other modules load, as some read it at once.
for (const name of ["localStorage", "sessionStorage"]) {
  try {
    window[name].getItem("x");
  } catch {
    const kept = new Map();
    const store = {
      getItem: (key) => (kept.has(String(key)) ? kept.get(String(key)) : null),
      setItem: (key, value) => void kept.set(String(key), String(value)),
      removeItem: (key) => void kept.delete(String(key)),
      clear: () => kept.clear(),
      key: (n) => [...kept.keys()][n] ?? null,
      get length() {
        return kept.size;
      },
    };
    Object.defineProperty(window, name, { value: store, configurable: true });
  }
}

const waiting = new Map(); // id -> [resolve, reject]
const heard = {}; // notification -> handler
let last = 0;
const say = (message) => window.parent.postMessage({ jsonrpc: "2.0", ...message }, "*");

function ask(method, params) {
  const id = ++last;
  say({ id, method, params });
  return new Promise((resolve, reject) => waiting.set(id, [resolve, reject]));
}

window.addEventListener("message", ({ source, data }) => {
  if (source !== window.parent || data?.jsonrpc !== "2.0") return;
  if (data.method) {
    // What the AI app asks of the frame (is it there, is it ready to go) gets a plain yes.
    if (data.id !== undefined) say({ id: data.id, result: {} });
    heard[data.method]?.(data.params || {});
    return;
  }
  const [resolve, reject] = waiting.get(data.id) || [];
  waiting.delete(data.id);
  if (data.error) reject?.(new Error(data.error.message));
  else resolve?.(data.result);
});

let part = "";

/** The answer to an API address, as a Response, through the AI app. */
async function read(address) {
  const result = await ask("tools/call", { name: "vibesynergy_show_data", arguments: { part, path: address.replace(/^api\//, "") } });
  const answer = result?.structuredContent;
  if (result?.isError || !answer) throw new Error(result?.content?.[0]?.text || "no answer");
  const body = answer.base64 === undefined ? answer.body : Uint8Array.from(atob(answer.base64), (c) => c.charCodeAt(0));
  return new Response(body, { status: answer.status, headers: { "content-type": answer.type } });
}

// A picture from the API cannot load by its address here: it is read like the rest.
async function picture(img) {
  const address = img.getAttribute("src");
  if (!address?.startsWith("api/")) return;
  img.removeAttribute("src");
  try {
    const blob = await (await read(address)).blob();
    const reader = new FileReader();
    reader.addEventListener("load", () => img.setAttribute("src", reader.result));
    reader.readAsDataURL(blob);
  } catch {
    img.dispatchEvent(new Event("error"));
  }
}

function watchPictures(root) {
  new MutationObserver((records) => {
    for (const { target, addedNodes } of records) {
      if (target.localName === "img") picture(target);
      for (const node of addedNodes) if (node.nodeType === 1) [node, ...node.querySelectorAll("img")].forEach((el) => el.localName === "img" && picture(el));
    }
  }).observe(root, { childList: true, subtree: true, attributes: true, attributeFilter: ["src"] });
}

function openLinks(event) {
  const link = event.target.closest("a[href]");
  if (!link) return;
  const href = link.getAttribute("href");
  const url = href.startsWith("#/") ? `${HOME}/${href}` : /^https?:/.test(href) ? href : "";
  event.preventDefault();
  if (url) ask("ui/open-link", { url }).catch(() => {});
}

async function draw(host, { shown, language }) {
  part = shown.part;
  const [{ readThrough }, { setLanguage, t }, { hydrateParts }, { hydrateExercises }] = await Promise.all([
    import("./api.js"),
    import("./i18n.js"),
    import("./chat_parts.js"),
    import("./chat_exercises.js"),
  ]);
  readThrough(read);
  await setLanguage(language || "auto");
  host.replaceChildren();
  const slot = document.createElement("div");
  const exercises = part === "exercises";
  slot.className = exercises ? "chat-exercises-slot" : "chat-part-slot";
  slot.dataset[exercises ? "chatExercises" : "chatPart"] = JSON.stringify(shown);
  slot.dataset.place = "ai-frame";
  host.append(slot);
  await (exercises ? hydrateExercises : hydrateParts)(host);
  if (!slot.childElementCount) return failed(host);
  host.removeAttribute("aria-busy");
}

async function failed(host) {
  const { t } = await import("./i18n.js");
  const line = document.createElement("p");
  line.className = "sub";
  line.setAttribute("role", "alert");
  line.textContent = t("This part could not load");
  host.replaceChildren(line);
  host.removeAttribute("aria-busy");
}

async function start() {
  const host = document.getElementById("part");
  const look = ({ theme }) => theme && document.documentElement.setAttribute("data-theme", theme);
  watchPictures(host);
  document.addEventListener("click", openLinks);
  heard["ui/notifications/host-context-changed"] = look;
  heard["ui/notifications/tool-result"] = ({ structuredContent, content, isError }) => {
    if (isError) return failed(host);
    const answer = structuredContent || JSON.parse(content?.[0]?.text || "null");
    draw(host, answer).catch(() => failed(host));
  };
  heard["ui/notifications/tool-cancelled"] = () => failed(host);
  const { hostContext } = (await ask("ui/initialize", {
    protocolVersion: PROTOCOL,
    appInfo: { name: "vibesynergy", version: "1" },
    appCapabilities: { availableDisplayModes: ["inline", "fullscreen"] },
  })) || {};
  look(hostContext || {});
  say({ method: "ui/notifications/initialized" });
  let height = 0;
  new ResizeObserver(() => {
    const now = Math.ceil(document.body.getBoundingClientRect().height);
    if (now !== height) say({ method: "ui/notifications/size-changed", params: { width: document.documentElement.clientWidth, height: (height = now) } });
  }).observe(document.body);
}

start();
