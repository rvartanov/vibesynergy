// The Knowledge base section (#331): the wiki that ships with VibeSynergy. One tab row in the
// More menu (Methods, Workouts, Articles, Rules, Sources, Changes) and a search over all of it
// above the tabs (nav.js). Shipped articles are read-only; "custom" ones are the athlete's
// own; notes steer how an article applies to this athlete. Lists are accordions (#334): one
// closed row per item with a one-line summary and quiet icons (custom, has notes), each with
// an accessible name. Archived articles sit behind "Show archived", read-only.
// Notes (#331 step 3): on any article you add, change and remove a note, each with an explicit
// Save and an Undo through the change log. A custom article is your own: new in each section
// (title, text, sources; or ask your AI coach to draft it) and editable; a shipped one shows
// no edit control.
import { shortText, summarySpan } from "./accordion.js";
import { bindChangeEntries } from "./change_entry.js";
import { get, post } from "./api.js";
import { coachTalkHtml } from "./coach_talk.js";
import { dropForm, keepForms, markClean } from "./dirty_forms.js";
import { bindDecisions, changeAuthor, changesCard, gradeLabel, proposalCard, statusLabel } from "./coach_knowledge.js";
import { esc, userDateTime } from "./format.js";
import { N, t } from "./i18n.js";
import { bindEditorial, lintCard } from "./kb_lint.js";
import { gradeChip } from "./symbols.js";

const TITLES = {
  methods: N("Methods"),
  workouts: N("Workouts"),
  articles: N("Articles"),
  rules: N("Rules"),
  sources: N("Sources"),
  changes: N("Changes"),
  search: N("Search results"),
};
const INTRO = {
  methods: N("How training is built: the methods behind your plan, and the AI coach's own."),
  workouts: N("The method behind the workouts and the exercise library."),
  articles: N("What the research says, and how to use it."),
  rules: N("The rules your AI coach takes from the articles."),
  sources: N("The studies and guides the articles rest on."),
  changes: N("What changed in the knowledge base, with undo, and what waits for you."),
};
const KIND = { article: N("Article"), rule: N("Rule"), source: N("Source") };
const MARK_PATHS = {
  custom: '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
  departs: '<path d="M12 3 2 20h20L12 3Z"/><path d="M12 10v5"/><path d="M12 18h.01"/>',
  notes: '<path d="M15.5 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V8.5L15.5 3Z"/><path d="M15 3v6h6"/>',
};

// A quiet icon with its name for screen readers and as a tooltip (never a text label).
function mark(kind, label) {
  const name = esc(label);
  return `<span class="kb-mark" title="${name}"><svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${MARK_PATHS[kind]}</svg><span class="visually-hidden">${name}</span></span>`;
}

function marks(item) {
  return `${item.custom ? mark("custom", t("Custom article")) : ""}${item.notes ? mark("notes", t("Has notes: {count}", { count: item.notes })) : ""}`;
}

export const articleHref = (slug) => `#/kb/article/${encodeURIComponent(slug)}`;

function shell(view, tab, { heading, intro } = {}) {
  const title = heading || t(TITLES[tab]);
  document.title = `${title} · ${t("Knowledge base")} · VibeSynergy`;
  view.innerHTML = `<div class="page-head"><div><h1>${esc(title)}</h1>${intro ? `<p class="sub">${esc(intro)}</p>` : ""}</div></div>
    <div data-kb-tab></div>`;
  return view.querySelector("[data-kb-tab]");
}

function row(group, { id = "", open = false, title, summary = "", extra = "", body }) {
  return `<details class="collapsible kb-row" name="${group}"${id ? ` id="${esc(id)}"` : ""}${open ? " open" : ""}>
    <summary><span class="kb-row-title">${esc(title)}</span>${extra}${summary ? ` ${summarySpan(shortText(summary, 90))}` : ""}</summary>
    <div class="kb-row-body">${body}</div>
  </details>`;
}

// Writes -----------------------------------------------------------------------------------

// What the last write said, shown once after the page is drawn again (with its Undo).
let flash = null;

function flashHtml() {
  return `<div class="notice" role="status" tabindex="-1" data-kb-flash hidden></div>`;
}

function showFlash(body) {
  const box = body.querySelector("[data-kb-flash]");
  if (!flash || !box) return;
  const { text, change } = flash;
  flash = null;
  box.hidden = false;
  box.replaceChildren(document.createTextNode(text));
  if (change) {
    const undo = document.createElement("button");
    undo.type = "button";
    undo.className = "btn";
    undo.dataset.kbUndo = String(change);
    undo.textContent = t("Undo");
    box.append(document.createTextNode(" "), undo);
  }
  box.focus();
}

function bindUndo(body, reload) {
  body.querySelector("[data-kb-undo]")?.addEventListener("click", async (event) => {
    const button = event.currentTarget;
    button.disabled = true;
    try {
      await post(`changes/kb_change/${button.dataset.kbUndo}/revert`);
      flash = { text: t("Undone.") };
      await reload();
    } catch {
      button.disabled = false;
      const box = body.querySelector("[data-kb-flash]");
      box.firstChild.textContent = t("Couldn't undo. It changed again since.");
    }
  });
}

const SAVE_FAILED = N("Couldn't save. Check your connection and try again.");

function fail(form) {
  const box = form.querySelector("[data-form-error]");
  box.hidden = false;
  box.textContent = t(SAVE_FAILED);
}

// "Citation, optionally with a link" per line.
function sourcesOf(text) {
  return String(text || "").split("\n").map((line) => line.trim()).filter(Boolean).map((line) => {
    const link = line.match(/https?:\/\/\S+/);
    const citation = line.replace(/https?:\/\/\S+/, "").replace(/[\s,;:–-]+$/, "").trim();
    return { citation: citation || line, url: link ? link[0] : null };
  });
}

const SECTION_NAME = { methods: N("method"), workouts: N("exercise or workout"), articles: N("article") };

function newArticleHtml(tab, meta) {
  const key = `kb-new-${tab}`;
  const draft = meta?.coach_chat
    ? `<form data-dirty-key="kb-draft" class="kb-draft" data-draft>
        <div class="settings-field settings-wide"><label for="kb-draft-about">${esc(t("Or ask your AI coach to draft it: what is it about?"))}</label>
          <textarea class="btn" id="kb-draft-about" name="about" rows="3" maxlength="2000"></textarea></div>
        <button class="btn" type="submit">${esc(t("Ask your AI coach to draft it"))}</button>
      </form>`
    : `<p>${coachTalkHtml(meta, t("Ask your AI coach to draft it"), "data-draft-off")}</p>`;
  return `<section class="card" aria-labelledby="kb-new-title" data-new-article>
    <h2 id="kb-new-title">${esc(t("New custom article"))}</h2>
    <p><button class="btn" type="button" data-new-open aria-expanded="false" aria-controls="kb-new-form">${esc(t("New custom article"))}</button></p>
    <form id="kb-new-form" data-keep data-dirty-key="${key}" hidden>
      <div class="settings-field settings-wide"><label for="kb-new-name">${esc(t("Title"))}</label>
        <input class="btn" id="kb-new-name" name="title" maxlength="200" required></div>
      <div class="settings-field settings-wide"><label for="kb-new-text">${esc(t("Text"))}</label>
        <textarea class="btn kb-editor" id="kb-new-text" name="body_md" rows="10" maxlength="50000" required></textarea></div>
      <div class="settings-field settings-wide"><label for="kb-new-sources">${esc(t("Sources, one per line (a link is fine)"))}</label>
        <textarea class="btn" id="kb-new-sources" name="sources" rows="3" maxlength="4000"></textarea></div>
      <p class="error-text" role="alert" data-form-error hidden></p>
      <div class="kb-actions"><button class="btn primary" type="submit">${esc(t("Save"))}</button>
        <button class="btn" type="button" data-new-cancel>${esc(t("Cancel"))}</button></div>
    </form>
    ${draft}
  </section>`;
}

function bindNewArticle(body, tab) {
  const card = body.querySelector("[data-new-article]");
  if (!card) return;
  const key = `kb-new-${tab}`;
  const opener = card.querySelector("[data-new-open]");
  const form = card.querySelector("#kb-new-form");
  const show = (open, { focus = true } = {}) => {
    form.hidden = !open;
    opener.setAttribute("aria-expanded", String(open));
    if (open && focus) form.querySelector("[name=title]").focus();
  };
  opener.addEventListener("click", () => show(form.hidden));
  const cancel = () => {
    form.reset();
    dropForm(key, key);
    show(false);
    opener.focus();
  };
  form.querySelector("[data-new-cancel]").addEventListener("click", cancel);
  form.addEventListener("keydown", (event) => {
    if (event.key === "Escape") cancel();
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const data = new FormData(form);
    try {
      const { data: saved } = await post("kb/custom", {
        section: tab,
        title: data.get("title"),
        body_md: data.get("body_md"),
        sources: sourcesOf(data.get("sources")),
      });
      dropForm(key, key);
      flash = { text: t("Saved. It is your own article now.") };
      location.hash = `#/kb/${tab}/${encodeURIComponent(saved.slug)}`;
    } catch {
      fail(form);
    }
  });
  keepForms(card, key, { reveal: () => show(true, { focus: false }) });
  card.querySelector("[data-draft]")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const about = new FormData(event.currentTarget).get("about")?.toString().trim() || "";
    const { askChat } = await import("./chat.js");
    const text = t("Please draft a custom {section} article for my knowledge base about: {about}. Save it as my own article, with sources.", {
      section: t(SECTION_NAME[tab]),
      about: about || t("(I will tell you)"),
    });
    await askChat(event.submitter || card, { text });
  });
  card.querySelector("[data-draft-off]")?.addEventListener("click", (event) => event.preventDefault());
}

// Methods, Workouts, Articles ------------------------------------------------------------

async function renderList(view, tab, { query, stale, meta }) {
  const archived = query?.get?.("archived") === "1";
  const { data } = await get("kb/list", { tab, archived: archived ? "true" : "false" });
  if (stale()) return;
  const body = shell(view, tab, { intro: t(INTRO[tab]) });
  const count = data.archived_count || 0;
  const filter = count || archived
    ? `<p><label class="check"><input type="checkbox" data-archived${archived ? " checked" : ""}> ${esc(t("Show archived"))}${archived ? "" : ` (${count})`}</label></p>`
    : "";
  const rows = data.articles.length
    ? data.articles.map((item) => row(`kb-${tab}`, {
      title: item.title,
      summary: item.used_for,
      extra: marks(item),
      body: `${item.used_for ? `<p class="kb-body">${esc(item.used_for)}</p>` : ""}
        <p class="sub">${esc([statusLabel(item.status), item.evidence_grade ? gradeLabel(item.evidence_grade) : "", t("Changed {when}", { when: userDateTime(item.updated_at) })].filter(Boolean).join(" · "))}</p>
        <p><a class="btn" href="#/kb/${tab}/${encodeURIComponent(item.slug)}">${esc(t("Read the article"))}</a></p>`,
    })).join("")
    : `<p class="empty">${esc(archived ? t("No archived articles here.") : t("Nothing here yet."))}</p>`;
  const canWrite = !meta?.share && !archived;
  body.innerHTML = `${flashHtml()}${canWrite ? newArticleHtml(tab, meta) : ""}${filter}<section class="card" aria-label="${esc(t(TITLES[tab]))}">${archived ? `<p class="notice info" role="status">${esc(t("Archived articles are read-only. Your AI coach no longer uses them."))}</p>` : ""}${rows}</section>
    ${tab === "workouts" && !archived ? `<section class="card" aria-labelledby="kb-ready" data-ready-workouts><h2 id="kb-ready">${esc(t("Workout library"))}</h2><p class="sub">${esc(t("The ready workouts and your own are in Training."))} <a href="#/workouts">${esc(t("Open the Workouts library"))}</a></p></section>` : ""}`;
  if (canWrite) bindNewArticle(body, tab);
  showFlash(body);
  bindUndo(body, () => renderList(view, tab, { query, stale, meta }));
  body.querySelector("[data-archived]")?.addEventListener("change", (event) => {
    location.hash = `#/kb/${tab}${event.currentTarget.checked ? "?archived=1" : ""}`;
  });
}

// Rules and Sources ------------------------------------------------------------------------

async function renderRules(view, args, { stale }) {
  const { data } = await get("kb/rules");
  if (stale()) return;
  const body = shell(view, "rules", { intro: t(INTRO.rules) });
  const wanted = (args[1] || "").toUpperCase();
  body.innerHTML = `<section class="card" aria-label="${esc(t("Rules"))}">${data.rules.length
    ? data.rules.map((rule) => row("kb-rules", {
      id: `rule-${rule.id}`,
      open: rule.id.toUpperCase() === wanted,
      title: rule.id,
      summary: rule.text,
      extra: rule.custom ? mark("custom", t("Custom article")) : "",
      body: `<p class="kb-body">${esc(rule.text)}</p>
        <p class="sub">${gradeChip(rule.grade, gradeLabel(rule.grade))}</p>
        <p>${esc(t("From:"))} <a href="${articleHref(rule.article)}">${esc(rule.article_title)}</a></p>`,
    })).join("")
    : `<p class="empty">${esc(t("Nothing here yet."))}</p>`}</section>`;
  body.querySelector("details[open]")?.scrollIntoView?.({ block: "nearest" });
}

async function renderSources(view, { stale }) {
  const { data } = await get("kb/sources");
  if (stale()) return;
  const body = shell(view, "sources", { intro: t(INTRO.sources) });
  body.innerHTML = `<section class="card" aria-label="${esc(t("Sources"))}">${data.sources.length
    ? data.sources.map((source) => row("kb-sources", {
      title: shortText(source.citation, 70),
      body: `<p class="kb-body">${esc(source.citation)}</p>
        ${source.url ? `<p><a href="${esc(source.url)}" rel="noopener noreferrer">${esc(source.url)}</a></p>` : ""}
        <p>${esc(t("Used in:"))} <a href="${articleHref(source.article)}">${esc(source.article_title)}</a></p>`,
    })).join("")
    : `<p class="empty">${esc(t("Nothing here yet."))}</p>`}</section>`;
}

// Changes ----------------------------------------------------------------------------------

async function renderChanges(view, { stale, share }) {
  const { data } = await get("kb/changes");
  if (stale()) return;
  const body = shell(view, "changes", { intro: t(INTRO.changes) });
  const can = !share || share.can_write; // the proposals; the rest is the owner's
  const waiting = data.proposals || [];
  body.innerHTML = `<p class="notice info" id="kb-status" role="status" hidden></p>
    ${waiting.length
    ? `<section class="card" aria-labelledby="kb-waiting"><h2 id="kb-waiting">${esc(t("Changes waiting for you"))}</h2>
      ${waiting.map((proposal) => proposalCard(proposal, { canDecide: can })).join("")}</section>`
    : ""}
    ${changesCard(data.changes, { canAct: !share }) || `<section class="card"><p class="empty">${esc(t("No changes yet."))}</p></section>`}
    ${lintCard(data.warnings, data.editorial, { canUndo: !share })}`;
  const refresh = () => renderChanges(view, { stale, share });
  const again = async () => {
    if (stale() || !view.isConnected) return;
    await refresh();
  };
  bindEditorial(body, again);
  bindChangeEntries(body, again);
  if (waiting.length) bindDecisions(view, stale, refresh);
}

// Search -----------------------------------------------------------------------------------

async function renderSearch(view, { query, stale }) {
  const text = (query?.get?.("q") || "").trim();
  const body = shell(view, "search", { intro: text ? t("Results for “{query}”.", { query: text }) : "" });
  if (!text) {
    body.innerHTML = `<p class="empty">${esc(t("Type a word to search the whole knowledge base."))}</p>`;
    return;
  }
  let data;
  try {
    data = (await get("kb/search", { q: text })).data;
  } catch {
    if (stale()) return;
    body.innerHTML = `<p class="empty">${esc(t("Nothing found. Try another word."))}</p>`;
    return;
  }
  if (stale()) return;
  body.innerHTML = data.hits.length
    ? `<section class="card" aria-label="${esc(t("Search results"))}"><ul class="kb-list">${data.hits.map((hit) => {
      const href = hit.kind === "rule"
        ? `#/kb/rules/${encodeURIComponent(hit.ref)}`
        : hit.section === "coach" ? `#/coach/prompts/${encodeURIComponent(hit.article_slug)}` : articleHref(hit.article_slug);
      const where = hit.kind === "article" ? "" : ` · ${esc(hit.article_title)}`;
      return `<li><a href="${href}">${esc(hit.title)}</a>${hit.custom ? ` ${mark("custom", t("Custom article"))}` : ""}
        <div class="sub">${esc(t(KIND[hit.kind] || hit.kind))}${where}</div>
        ${hit.snippet ? `<div class="kb-body">${esc(hit.snippet)}</div>` : ""}</li>`;
    }).join("")}</ul></section>`
    : `<p class="empty">${esc(t("Nothing found. Try another word."))}</p>`;
}

// One article ------------------------------------------------------------------------------

const ruleLink = (id) => `<a href="#/kb/rules/${encodeURIComponent(id)}">${esc(id)}</a>`;

function noteItem(note, canWrite) {
  const id = esc(note.id);
  const tools = canWrite
    ? `<div class="kb-actions"><button class="btn small" type="button" data-note-edit="${id}">${esc(t("Edit"))}</button>
        <button class="btn small" type="button" data-note-remove="${id}">${esc(t("Remove"))}</button></div>
      <form data-note-form="${id}" data-dirty-key="kb-note-${id}" hidden>
        <div class="settings-field settings-wide"><label for="kb-note-text-${id}">${esc(t("Note"))}</label>
          <textarea class="btn" id="kb-note-text-${id}" name="text" rows="4" maxlength="4000" required>${esc(note.text)}</textarea></div>
        <p class="error-text" role="alert" data-form-error hidden></p>
        <div class="kb-actions"><button class="btn primary" type="submit">${esc(t("Save"))}</button>
          <button class="btn" type="button" data-note-cancel>${esc(t("Cancel"))}</button></div>
      </form>`
    : "";
  const departs = (note.departs_from || []).length
    ? `<p class="sub kb-departs" data-departs><svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${MARK_PATHS.departs}</svg> ${esc(t("Departs from rule {rules}", { rules: "\u0001" })).replace("\u0001", note.departs_from.map(ruleLink).join(", "))}</p>`
    : "";
  return `<li data-note="${id}"><div class="kb-body" data-note-text>${esc(note.text)}</div>${departs}
    <div class="sub">${esc(changeAuthor(note.author))} · ${esc(userDateTime(note.created_at))}</div>${tools}</li>`;
}

function notesBlock(article, canWrite) {
  const notes = article.notes || [];
  return `<section class="card" aria-labelledby="kb-notes" data-notes>
    <h2 id="kb-notes">${esc(t("Notes"))}</h2>
    ${notes.length
    ? `<p class="sub">${esc(t("Notes steer how this article applies to you. They add to it and never override a method or a safety rule."))}</p>
      <ul class="kb-list">${notes.map((note) => noteItem(note, canWrite)).join("")}</ul>`
    : `<p class="empty">${esc(t("No notes on this article."))}</p>`}
    ${canWrite ? `<p><button class="btn" type="button" data-note-add aria-expanded="false" aria-controls="kb-note-new">${esc(t("Add a note"))}</button></p>
      <form id="kb-note-new" data-keep data-dirty-key="kb-note-new:${esc(article.slug)}" hidden>
        <div class="settings-field settings-wide"><label for="kb-note-new-text">${esc(t("Note"))}</label>
          <textarea class="btn" id="kb-note-new-text" name="text" rows="4" maxlength="4000" required></textarea></div>
        <p class="error-text" role="alert" data-form-error hidden></p>
        <div class="kb-actions"><button class="btn primary" type="submit">${esc(t("Save"))}</button>
          <button class="btn" type="button" data-note-new-cancel>${esc(t("Cancel"))}</button></div>
      </form>` : ""}
  </section>`;
}

function bindNotes(body, article, reload) {
  const card = body.querySelector("[data-notes]");
  const key = `kb-note-new:${article.slug}`;
  const opener = card.querySelector("[data-note-add]");
  const form = card.querySelector("#kb-note-new");
  const show = (open, { focus = true } = {}) => {
    form.hidden = !open;
    opener.setAttribute("aria-expanded", String(open));
    if (open && focus) form.querySelector("textarea").focus();
  };
  opener.addEventListener("click", () => show(form.hidden));
  const cancel = () => {
    form.reset();
    dropForm(key, key);
    show(false);
    opener.focus();
  };
  form.querySelector("[data-note-new-cancel]").addEventListener("click", cancel);
  form.addEventListener("keydown", (event) => {
    if (event.key === "Escape") cancel();
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
      const { data } = await post("kb/note", { slug: article.slug, text: new FormData(form).get("text") });
      dropForm(key, key);
      flash = { text: t("Note added."), change: data.change };
      await reload();
    } catch {
      fail(form);
    }
  });
  keepForms(card, key, { reveal: () => show(true, { focus: false }) });
  for (const item of card.querySelectorAll("[data-note]")) {
    const id = item.dataset.note;
    const edit = item.querySelector("[data-note-edit]");
    const editor = item.querySelector("[data-note-form]");
    const close = () => {
      editor.reset();
      markClean(editor.dataset.dirtyKey);
      editor.hidden = true;
      item.querySelector("[data-note-text]").hidden = false;
      edit.focus();
    };
    edit.addEventListener("click", () => {
      editor.hidden = false;
      item.querySelector("[data-note-text]").hidden = true;
      editor.querySelector("textarea").focus();
    });
    editor.querySelector("[data-note-cancel]").addEventListener("click", close);
    editor.addEventListener("keydown", (event) => {
      if (event.key === "Escape") close();
    });
    editor.addEventListener("submit", async (event) => {
      event.preventDefault();
      try {
        const { data } = await post("kb/note/edit", { id, text: new FormData(editor).get("text") });
        flash = { text: t("Note changed."), change: data.change };
        await reload();
      } catch {
        fail(editor);
      }
    });
    item.querySelector("[data-note-remove]").addEventListener("click", async (event) => {
      event.currentTarget.disabled = true;
      try {
        const { data } = await post("kb/note/remove", { id });
        flash = { text: t("Note removed."), change: data.change };
        await reload();
      } catch {
        event.currentTarget.disabled = false;
        flash = { text: t(SAVE_FAILED) };
        showFlash(body);
      }
    });
  }
}

// Your own article: the text with an explicit Save, more sources, archive and bring back.
function editorHtml(article, canEdit) {
  return `<div class="kb-actions">${canEdit ? `<button class="btn" type="button" data-edit-open aria-expanded="false" aria-controls="kb-edit-form">${esc(t("Edit"))}</button>` : ""}
      <button class="btn" type="button" data-archive>${esc(article.archived ? t("Bring back") : t("Archive"))}</button></div>
    <form id="kb-edit-form" data-dirty-key="kb-edit:${esc(article.slug)}" hidden>
      <div class="settings-field settings-wide"><label for="kb-edit-title">${esc(t("Title"))}</label>
        <input class="btn" id="kb-edit-title" name="title" maxlength="200" value="${esc(article.title)}" required></div>
      <div class="settings-field settings-wide"><label for="kb-edit-text">${esc(t("Text"))}</label>
        <textarea class="btn kb-editor" id="kb-edit-text" name="body_md" rows="14" maxlength="50000" required>${esc(article.body_md)}</textarea></div>
      <div class="settings-field settings-wide"><label for="kb-edit-sources">${esc(t("Add sources, one per line (a link is fine)"))}</label>
        <textarea class="btn" id="kb-edit-sources" name="sources" rows="3" maxlength="4000"></textarea></div>
      <p class="error-text" role="alert" data-form-error hidden></p>
      <div class="kb-actions"><button class="btn primary" type="submit">${esc(t("Save"))}</button>
        <button class="btn" type="button" data-edit-cancel>${esc(t("Cancel"))}</button></div>
    </form>`;
}

function bindEditor(body, article, reload) {
  const card = body.querySelector("[data-article]");
  const opener = card.querySelector("[data-edit-open]");
  const form = card.querySelector("#kb-edit-form");
  const text = card.querySelector("[data-article-text]");
  const show = (open) => {
    form.hidden = !open;
    text.hidden = open;
    opener?.setAttribute("aria-expanded", String(open));
    if (open) form.querySelector("[name=title]").focus();
  };
  opener?.addEventListener("click", () => show(form.hidden));
  form.querySelector("[data-edit-cancel]").addEventListener("click", () => {
    form.reset();
    markClean(form.dataset.dirtyKey);
    show(false);
    opener?.focus();
  });
  const save = async (extra = {}) => {
    const data = new FormData(form);
    await post("kb/custom/edit", {
      slug: article.slug,
      expected_version: Number(card.dataset.version),
      title: data.get("title"),
      body_md: data.get("body_md"),
      sources: sourcesOf(data.get("sources")),
      ...extra,
    });
  };
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
      await save();
      flash = { text: t("Saved.") };
      await reload();
    } catch (error) {
      if (error?.english === "stale") {
        form.querySelector("[data-form-error]").hidden = false;
        form.querySelector("[data-form-error]").textContent = t("This article changed in the meantime. Reload to see the latest text before you edit.");
      } else fail(form);
    }
  });
  card.querySelector("[data-archive]").addEventListener("click", async (event) => {
    event.currentTarget.disabled = true;
    try {
      await save({ status: article.archived ? "active" : "archived" });
      flash = { text: article.archived ? t("Back in use.") : t("Archived. You can bring it back here.") };
      await reload();
    } catch {
      event.currentTarget.disabled = false;
      flash = { text: t(SAVE_FAILED) };
      showFlash(body);
    }
  });
}

function detailsBlock(article) {
  const history = article.history || [];
  return `<details class="collapsible" name="kb-article-details" data-details>
    <summary><span>${esc(t("Details"))}</span> ${summarySpan(`${article.custom ? t("Custom article") : t("Shipped article")} · ${t("Version {version}", { version: article.version })}`)}</summary>
    <dl class="kb-details">
      <dt>${esc(t("Layer"))}</dt><dd>${esc(article.custom ? t("Custom article") : t("Shipped article"))}</dd>
      <dt>${esc(t("Status"))}</dt><dd>${esc(statusLabel(article.status))}</dd>
      <dt>${esc(t("Topic"))}</dt><dd>${esc(article.topic)}</dd>
      <dt>${esc(t("Changed"))}</dt><dd>${esc(userDateTime(article.updated_at))}</dd>
    </dl>
    <h3>${esc(t("Versions"))}</h3>
    <ul class="kb-list">${history.map((version) => `<li>${esc(t("Version {version}", { version: version.version }))} · ${esc(changeAuthor(version.author))} · ${esc(userDateTime(version.created_at))}</li>`).join("")}</ul>
  </details>`;
}

async function renderArticle(view, tab, slug, { stale, share }) {
  let reply;
  try {
    reply = await get("kb/article", { slug });
  } catch {
    if (stale()) return;
    const body = shell(view, "methods", { heading: t("Article") });
    body.innerHTML = `<div class="notice error" role="alert">${esc(t("That article is no longer here."))}</div>
      <p><a href="#/kb/methods">${esc(t("Back to the list"))}</a></p>`;
    return;
  }
  if (stale()) return;
  const article = reply.data;
  const canWrite = !share && !article.archived;
  // The address names the section the article is in; another one is corrected in place.
  const here = article.section === "coach" ? `#/coach/prompts/${encodeURIComponent(slug)}` : `#/kb/${article.section}/${encodeURIComponent(article.slug)}`;
  if (tab !== article.section && location.hash.split("?")[0] !== here) {
    location.replace(here);
    return;
  }
  const body = shell(view, article.section, { heading: article.title });
  const rules = article.rules || [];
  const cited = article.cited_rules || [];
  const sources = article.sources || [];
  body.innerHTML = `
    <p><a href="#/kb/${article.section}">${esc(t("Back to the list"))}</a></p>
    ${flashHtml()}
    ${changesCard(article.changes, { canAct: !share })}
    ${article.archived ? `<p class="notice info" role="status">${esc(t("This article is archived. It is read-only and your AI coach no longer uses it."))}</p>` : ""}
    <section class="card" data-article aria-labelledby="kb-article-text" data-version="${esc(String(article.version))}">
      <h2 id="kb-article-text">${esc(t("Article"))} ${marks({ custom: article.custom, notes: 0 })}</h2>
      <p class="sub">${gradeChip(article.evidence_grade, gradeLabel(article.evidence_grade))}</p>
      ${article.used_for ? `<p class="sub">${esc(t("Used for"))}: ${esc(article.used_for)}</p>` : ""}
      ${article.supplements_article ? `<p class="sub">${esc(t("Adds to:"))} <a href="${articleHref(article.supplements_article.slug)}">${esc(article.supplements_article.title)}</a></p>` : ""}
      ${article.fallback ? `<p class="sub" data-language-fallback>(${esc(t(article.language === "en" ? "Only in English" : "Only in Dutch"))})</p>` : ""}
      <div class="kb-body" data-article-text lang="${esc(article.language || "nl")}">${esc(article.body_md)}</div>
      ${!share && article.custom ? editorHtml(article, canWrite) : ""}
    </section>
    ${notesBlock(article, canWrite)}
    <section class="card" aria-labelledby="kb-sources">
      <h2 id="kb-sources">${esc(t("Sources"))}</h2>
      ${sources.length
    ? `<ul class="kb-list">${sources.map((source) => `<li>${esc(source.citation)}${source.url ? ` <a href="${esc(source.url)}" rel="noopener noreferrer">${esc(source.url)}</a>` : ""}</li>`).join("")}</ul>`
    : `<p class="empty">${esc(t("No sources on this article."))}</p>`}
    </section>
    ${rules.length || cited.length ? `<section class="card" aria-labelledby="kb-rules">
      <h2 id="kb-rules">${esc(t("Rules"))}</h2>
      <ul class="kb-list">${rules.map((rule) => `<li>${ruleLink(rule.id)}<div class="kb-body">${esc(rule.text)}</div></li>`).join("")}
      ${cited.map((rule) => `<li>${ruleLink(rule.id)} <span class="sub">${esc(t("cited in the text"))}</span></li>`).join("")}</ul>
    </section>` : ""}
    ${detailsBlock(article)}`;
  const reload = async () => {
    if (stale() || !view.isConnected) return;
    await renderArticle(view, tab, slug, { stale, share });
  };
  // A push about a change opens this page: its Restore and comment work here (#262).
  bindChangeEntries(body, reload);
  if (canWrite) bindNotes(body, article, reload);
  if (!share && article.custom) bindEditor(body, article, reload);
  showFlash(body);
  bindUndo(body, reload);
}

export async function render(view, { args = [], query, meta, stale }) {
  const info = meta?.data || {};
  const share = info.share || null;
  const [first = "methods", second] = args;
  if (first === "article" && second) return renderArticle(view, "", second, { stale, share });
  if (first === "search") return renderSearch(view, { query, stale });
  if (["methods", "workouts", "articles"].includes(first)) {
    if (second) return renderArticle(view, first, second, { stale, share });
    return renderList(view, first, { query, stale, meta: info });
  }
  if (first === "rules") return renderRules(view, args, { stale });
  if (first === "sources") return renderSources(view, { stale });
  if (first === "changes") return renderChanges(view, { stale, share });
  return renderList(view, "methods", { query, stale, meta: info });
}
