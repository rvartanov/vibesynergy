// Photos and files in a chat window (#1014, docs/design/chat-files.md), as parts any chat
// window can use: the plus with its choices and what waits above the message field
// (`fileField`), the photos and files of one message (`messageFiles`), one file large with what
// you can do with it (`openFile`) and the list of all files (`fileList`). They know no server
// and no message: `store` gives and keeps the files (waiting, kept, add, putIn, takeOut, remove,
// partUrl), and tells how a day is written (`when`) and how a PDF is read (`pdf`).
// Rules that go with them: nothing goes to the AI before Send, a photo goes without its place,
// removing means gone. Everything from a file is set as text.
import { ICONS, iconSvg } from "./ds_icons.js";
import { N, t } from "./i18n.js";

// Lucide shapes (ISC licence) the design system's set does not have yet.
const OWN_ICONS = {
  plus: '<path d="M5 12h14M12 5v14"/>',
  x: '<path d="M18 6 6 18M6 6l12 12"/>',
  camera:
    '<path d="M13.997 4a2 2 0 0 1 1.76 1.05l.486.9A2 2 0 0 0 18.003 7H20a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2h1.997a2 2 0 0 0 1.759-1.048l.489-.904A2 2 0 0 1 10.004 4z"/><circle cx="12" cy="13" r="3"/>',
  image: '<rect width="18" height="18" x="3" y="3" rx="2" ry="2"/><circle cx="9" cy="9" r="2"/><path d="m21 15-3.086-3.086a2 2 0 0 0-2.828 0L6 21"/>',
  file: '<path d="M6 22a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h8a2.4 2.4 0 0 1 1.704.706l3.588 3.588A2.4 2.4 0 0 1 20 8v12a2 2 0 0 1-2 2z"/><path d="M14 2v5a1 1 0 0 0 1 1h5"/>',
  download: '<path d="M12 15V3M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5"/>',
  "trash-2": '<path d="M3 6h18M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>',
  "message-square-plus":
    '<path d="M22 17a2 2 0 0 1-2 2H6.828a2 2 0 0 0-1.414.586l-2.202 2.202A.71.71 0 0 1 2 21.286V5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2zM12 8v6M9 11h6"/>',
};
for (const [name, body] of Object.entries(OWN_ICONS)) ICONS[name] ||= body;

const PHOTO_KINDS = "image/*";
const FILE_KINDS = ".pdf,.csv,.txt,.md,application/pdf,text/csv,text/plain";

const PROBLEMS = {
  empty: N("This file is empty."),
  kind: N("This kind of file does not work here. Choose a photo, a PDF, a CSV or a text file."),
  photo: N("This browser cannot open this photo. Save it as a JPEG and add it again."),
  unreadable: N("This file cannot be read. It may be damaged or locked with a password."),
  too_large: N("This file is too large. A file can be up to 20 MB."),
  too_long: N("This file is too long for the chat. Add only the part you want to ask about."),
  too_many: N("You can add up to 10 at a time. Send these first."),
  gone: N("This file is no longer there."),
};
const OTHER_PROBLEM = N("This did not work. Try again.");

export const problemText = (error) => t(PROBLEMS[error?.code] || OTHER_PROBLEM);

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function icon(name, size = 20) {
  const node = el("span", "chat-file-icon");
  node.innerHTML = iconSvg(name, { size });
  return node;
}

function button(className, words, iconName) {
  const node = el("button", className);
  node.type = "button";
  if (iconName) node.append(icon(iconName));
  if (words) node.append(el("span", null, words));
  return node;
}

/** What a file is called: a photo's own name (IMG_1234) says nothing. */
export const fileName = (file) => (file.kind === "photo" ? t("Photo") : file.name || t("File"));

const pagesText = (file) => (!file.pages ? "" : file.pages === 1 ? t("1 page") : t("{n} pages", { n: file.pages }));

/** Who made it and when: "From you · Thu 12-11-2026". */
export function aboutFile(file, when) {
  const from = file.origin === "athlete" ? t("From you") : t("From the AI coach");
  return [from, when(file.at)].filter(Boolean).join(" · ");
}

function picture(file, store, part = "thumb") {
  const node = el("img");
  node.src = store.partUrl(file.id, part);
  node.alt = "";
  node.decoding = "async";
  return node;
}

/**
 * The plus and what waits in the message field. `host` stands above the field, `plusHost` next
 * to Send. `photos()` gives why photos cannot be added now (a text), or nothing. `changed` hears
 * every change, `say` gets short messages. Returns `{load, set, files, busy}`.
 */
export function fileField({ host, plusHost, store, say, photos = () => "", changed = () => {} }) {
  let files = [];
  let adding = 0;
  const leaving = new Set(); // being taken out: they go with no message any more
  const strip = el("ul", "chat-waiting-files");
  strip.setAttribute("aria-label", t("Goes with your message"));
  const note = el("p", "sub chat-files-note");
  host.classList.add("chat-files-field");
  host.replaceChildren(strip, note);

  const plus = button("btn chat-plus", "", "plus");
  plus.setAttribute("aria-label", t("Add a photo or file"));
  plus.setAttribute("aria-expanded", "false");
  const menu = el("div", "chat-plus-menu");
  menu.hidden = true;
  const why = el("p", "sub chat-plus-why");
  why.id = `${host.id || "chat"}-photos-why`;
  const choices = [];
  const choice = (words, iconName, { accept, camera = false }) => {
    const input = el("input");
    input.type = "file";
    input.accept = accept;
    input.hidden = true;
    if (camera) input.setAttribute("capture", "environment");
    else input.multiple = true;
    input.addEventListener("change", () => {
      const chosen = [...input.files];
      input.value = ""; // the same file again is a new choice
      add(chosen);
    });
    const open = button("chat-plus-choice", words, iconName);
    open.addEventListener("click", () => {
      close();
      input.click();
    });
    choices.push({ open, photo: accept === PHOTO_KINDS });
    menu.append(open, input);
  };
  // A computer has no camera behind this choice: it would open the same file window.
  if (window.matchMedia("(pointer: coarse)").matches) choice(t("Take a photo"), "camera", { accept: PHOTO_KINDS, camera: true });
  choice(t("Choose a photo"), "image", { accept: PHOTO_KINDS });
  menu.append(why);
  choice(t("Choose a file"), "file", { accept: FILE_KINDS });
  plusHost.classList.add("chat-plus-host");
  plusHost.replaceChildren(plus, menu);

  function close({ focus = false } = {}) {
    menu.hidden = true;
    plus.setAttribute("aria-expanded", "false");
    document.removeEventListener("pointerdown", outside);
    if (focus) plus.focus();
  }
  function outside(event) {
    if (!plusHost.contains(event.target)) close();
  }
  plus.addEventListener("click", () => {
    if (!menu.hidden) return close();
    const reason = photos();
    why.textContent = reason || "";
    why.hidden = !reason;
    for (const { open, photo } of choices) {
      open.disabled = Boolean(photo && reason);
      if (open.disabled) open.setAttribute("aria-describedby", why.id);
      else open.removeAttribute("aria-describedby");
    }
    menu.hidden = false;
    plus.setAttribute("aria-expanded", "true");
    document.addEventListener("pointerdown", outside);
    menu.querySelector("button:not([disabled])")?.focus();
  });
  plusHost.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || menu.hidden) return;
    // Only the choices close, not the chat window around them.
    event.preventDefault();
    event.stopPropagation();
    close({ focus: true });
  });

  function draw() {
    const items = files.map((file) => {
      const item = el("li", `chat-waiting-file${file.kind === "photo" ? " photo" : ""}`);
      if (file.kind === "photo") {
        item.append(picture(file, store), el("span", "visually-hidden", fileName(file)));
      } else {
        const words = el("span", "chat-file-words");
        words.append(el("span", "chat-file-name", fileName(file)));
        if (file.pages) words.append(el("span", "sub", pagesText(file)));
        item.append(icon("file"), words);
      }
      const off = button("chat-file-off", "", "x");
      off.setAttribute("aria-label", t("Take out {name}", { name: fileName(file) }));
      off.addEventListener("click", () => takeOut(file, off));
      item.append(off);
      return item;
    });
    for (let i = 0; i < adding; i += 1) items.push(el("li", "chat-waiting-file sub", t("Adding…")));
    strip.replaceChildren(...items);
    host.hidden = !items.length;
    note.textContent = files.some((file) => file.kind === "photo" || file.pages)
      ? t("Goes to your AI service when you send it, without the place of a photo.")
      : t("Goes to your AI service when you send it.");
  }

  function set(next) {
    files = next;
    draw();
    changed(files);
  }

  async function add(chosen) {
    const { readFile } = await import("./file_reading.js");
    adding += chosen.length;
    draw();
    say("");
    // One after the other: reading a photo or PDF takes memory on a phone.
    for (const one of chosen) {
      try {
        const read = await readFile(one, { pdf: store.pdf, photos: !photos() });
        // A scan goes as pictures of its pages, so it needs a model that reads images too.
        const reason = read.pages || !read.name ? photos() : "";
        if (reason) say(reason);
        else {
          const added = await store.add(read);
          files = [...files, added]; // what was taken out meanwhile stays out
        }
      } catch (error) {
        say(problemText(error));
      }
      adding -= 1;
      set(files);
    }
  }

  async function takeOut(file, off) {
    off.disabled = true;
    leaving.add(file.id);
    try {
      const left = await store.takeOut(file.id);
      leaving.delete(file.id);
      set(left);
      plus.focus();
    } catch (error) {
      leaving.delete(file.id);
      off.disabled = false;
      say(problemText(error));
    }
  }

  draw();
  return {
    /** What waited here before, also from another device. */
    async load() {
      set(await store.waiting());
    },
    set,
    files: () => files.filter((file) => !leaving.has(file.id)),
    busy: () => adding > 0,
  };
}

/** What stands in a message where a photo or file was. */
export const removedLine = (file) => el("p", "sub", file.kind === "photo" ? t("A photo was removed.") : t("A file was removed."));

/** The photos and files of one message; `open(file, from)` shows one large. Null without any. */
export function messageFiles(files, { store, open }) {
  if (!files?.length) return null;
  const box = el("div", "chat-msg-files");
  for (const file of files) {
    if (file.removed) {
      box.append(removedLine(file));
      continue;
    }
    const photo = file.kind === "photo";
    const node = button(photo ? "chat-msg-photo" : "chat-msg-file", photo ? "" : fileName(file), photo ? null : "file");
    node.dataset.chatFile = file.id;
    if (photo) {
      const large = picture(file, store, "view");
      // The size is known, so the conversation does not jump when the photo comes in.
      if (file.width) [large.width, large.height] = [file.width, file.height];
      large.loading = "lazy";
      node.append(large);
      node.setAttribute("aria-label", t("Show the photo"));
    }
    node.addEventListener("click", () => open(file, node));
    box.append(node);
  }
  return box;
}

/**
 * One file with what you can do with it, over the chat. `insert(file)` puts it in the message
 * field (null: there is none now) and `removed(file)` hears that it is gone. The focus goes back to `from`.
 */
export function openFile(file, { store, from, insert, removed }) {
  const sheet = el("dialog", "chat-file-sheet");
  const title = el("h2", null, fileName(file));
  title.id = `file-${file.id}`;
  title.tabIndex = -1;
  sheet.setAttribute("aria-labelledby", title.id);
  const status = el("p", "sub");
  status.setAttribute("role", "status");
  const actions = el("div", "chat-file-actions");
  const head = el("div", "chat-head");
  const shut = button("btn", t("Close"));
  shut.addEventListener("click", () => sheet.close());
  head.append(title, shut);
  sheet.append(head, el("p", "sub", [pagesText(file), aboutFile(file, store.when)].filter(Boolean).join(" · ")));
  if (file.kind === "photo") {
    const large = picture(file, store, "view");
    large.className = "chat-file-large";
    large.alt = t("Photo");
    sheet.append(large);
  }

  const put = button("chat-file-action", t("Put in the conversation"), "message-square-plus");
  put.addEventListener("click", async () => {
    put.disabled = true;
    try {
      await insert(file);
      sheet.close();
    } catch (error) {
      put.disabled = false;
      status.textContent = problemText(error);
    }
  });
  const down = el("a", "chat-file-action");
  down.href = store.partUrl(file.id, file.kind === "photo" ? "view" : "file");
  down.download = file.kind === "photo" ? `${t("Photo").toLowerCase()}.jpg` : file.name || "";
  down.append(icon("download"), el("span", null, t("Download")));
  const off = button("chat-file-action", t("Remove"), "trash-2");
  // Gone is gone, so this one asks once, in the same place.
  const sure = el("div", "chat-file-sure");
  sure.hidden = true;
  const yes = button("btn danger", t("Remove for good"));
  const no = button("btn", t("Keep"));
  const both = el("p", "actions");
  both.append(yes, no);
  sure.append(el("p", null, t("It also goes from the conversations it stands in.")), both);
  const ask = (on) => {
    sure.hidden = !on;
    actions.hidden = on;
    (on ? no : off).focus();
  };
  off.addEventListener("click", () => ask(true));
  no.addEventListener("click", () => ask(false));
  yes.addEventListener("click", async () => {
    yes.disabled = true;
    try {
      await store.remove(file.id);
    } catch (error) {
      if (error?.code !== "gone") {
        yes.disabled = false;
        status.textContent = t("This file could not be removed. Try again.");
        return;
      }
    }
    sheet.close();
    removed(file);
  });
  actions.append(...(insert ? [put] : []), down, off);
  sheet.append(actions, sure, status);
  sheet.addEventListener("click", (event) => {
    if (event.target === sheet) sheet.close(); // the dark part around it
  });
  sheet.addEventListener("close", (event) => {
    event.stopPropagation();
    sheet.remove();
    if (from?.isConnected) from.focus();
  });
  document.body.append(sheet);
  sheet.showModal();
  title.focus();
}

/** The list of all files in `host`, newest first; a row opens one. Returns `{load}`. */
export function fileList(host, { store, open }) {
  const row = (file) => {
    const item = el("li");
    const node = button("chat-file-row");
    const mark = el("span", "chat-file-mark");
    mark.append(file.kind === "photo" ? picture(file, store) : icon("file", 24));
    const words = el("span", "chat-file-words");
    words.append(el("span", "chat-file-name", fileName(file)), el("span", "sub", aboutFile(file, store.when)));
    node.append(mark, words, icon("ellipsis"));
    node.addEventListener("click", () => open(file, node));
    item.append(node);
    return item;
  };
  return {
    async load() {
      host.replaceChildren(el("p", "sub", t("Loading…")));
      let files;
      try {
        files = await store.kept();
      } catch {
        const again = button("btn", t("Try again"));
        again.addEventListener("click", () => this.load());
        host.replaceChildren(el("p", "notice error", t("Your files could not load right now.")), again);
        return;
      }
      if (!files.length) {
        host.replaceChildren(el("p", "sub", t("Photos and files from your conversations come here. Add one with the plus next to Send.")));
        return;
      }
      const list = el("ul", "chat-file-list");
      list.append(...files.map(row));
      host.replaceChildren(list);
    },
  };
}

/** The two tabs on top of a chat window; `show(id)` hears which one is open. */
export function chatTabs(host, { ids, panels, show }) {
  const names = { talk: N("Conversation"), files: N("Files") };
  const tabs = Object.keys(names).map((id) => {
    const tab = button("chat-tab", t(names[id]));
    tab.id = `${ids}-tab-${id}`;
    tab.setAttribute("role", "tab");
    tab.setAttribute("aria-controls", panels[id].id);
    panels[id].setAttribute("role", "tabpanel");
    panels[id].setAttribute("aria-labelledby", tab.id);
    tab.addEventListener("click", () => pick(id));
    return [id, tab];
  });
  function pick(id, { focus = false } = {}) {
    for (const [other, tab] of tabs) {
      const on = other === id;
      tab.setAttribute("aria-selected", String(on));
      tab.tabIndex = on ? 0 : -1;
      panels[other].hidden = !on;
      if (on && focus) tab.focus();
    }
    show(id);
  }
  host.classList.add("chat-tabs");
  host.setAttribute("role", "tablist");
  host.addEventListener("keydown", (event) => {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    const now = tabs.findIndex(([, tab]) => tab.getAttribute("aria-selected") === "true");
    pick(tabs[(now + 1) % tabs.length][0], { focus: true });
  });
  host.replaceChildren(...tabs.map(([, tab]) => tab));
  pick("talk");
  return { pick };
}
