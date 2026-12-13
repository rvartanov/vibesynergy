// The Knowledge base section (#331): the wiki that ships with VibeSynergy. One tab row in the
// More menu (Methods, Workouts, Articles, Rules, Sources, Changes) and a search over all of it
// above the tabs (nav.js). Shipped articles are read-only; "custom" ones are the athlete's
// own; notes steer how an article applies to this athlete. Lists are accordions (#334): one
// closed row per item with a one-line summary and quiet icons (custom, has notes), each with
// an accessible name. Archived articles sit behind "Show archived", read-only.
import { shortText, summarySpan } from "./accordion.js";
import { bindChangeEntries } from "./change_entry.js";
import { get } from "./api.js";
import { bindDecisions, changeAuthor, changesCard, gradeLabel, proposalCard, statusLabel } from "./coach_knowledge.js";
import { esc, userDateTime } from "./format.js";
import { N, language, t } from "./i18n.js";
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
  workouts: N("The workout library: sessions, exercises and the values they use."),
  articles: N("What the research says, and how to use it."),
  rules: N("The rules your AI coach takes from the articles."),
  sources: N("The studies and guides the articles rest on."),
  changes: N("What changed in the knowledge base, with undo, and what waits for you."),
};
const KIND = { article: N("Article"), rule: N("Rule"), source: N("Source") };
const MARK_PATHS = {
  custom: '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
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

// Methods, Workouts, Articles ------------------------------------------------------------

async function renderList(view, tab, { query, stale }) {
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
  body.innerHTML = `${filter}<section class="card" aria-label="${esc(t(TITLES[tab]))}">${archived ? `<p class="notice info" role="status">${esc(t("Archived articles are read-only. Your AI coach no longer uses them."))}</p>` : ""}${rows}</section>
    ${tab === "workouts" && !archived ? `<section class="card" aria-labelledby="kb-ready" data-ready-workouts><h2 id="kb-ready">${esc(t("Ready workouts"))}</h2><p class="sub">${esc(t("The sessions your plan picks from."))}</p><div data-ready></div></section>` : ""}`;
  body.querySelector("[data-archived]")?.addEventListener("change", (event) => {
    location.hash = `#/kb/${tab}${event.currentTarget.checked ? "?archived=1" : ""}`;
  });
  if (tab === "workouts" && !archived) await fillReady(body, stale);
}

async function fillReady(body, stale) {
  const slot = body.querySelector("[data-ready]");
  let templates = [];
  try {
    templates = (await get("workout-library", { lang: language() })).data.templates || [];
  } catch {
    // the articles above stay; this list is extra
  }
  if (stale() || !slot) return;
  slot.innerHTML = templates.length
    ? templates.map((item) => row("kb-ready", {
      title: item.name,
      summary: item.purpose,
      body: `<p class="kb-body">${esc(item.purpose || "")}</p>`,
    })).join("")
    : `<p class="empty">${esc(t("Nothing here yet."))}</p>`;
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
  const can = !share || share.can_write;
  const waiting = data.proposals || [];
  body.innerHTML = `<p class="notice info" id="kb-status" role="status" hidden></p>
    ${waiting.length
    ? `<section class="card" aria-labelledby="kb-waiting"><h2 id="kb-waiting">${esc(t("Changes waiting for you"))}</h2>
      ${waiting.map((proposal) => proposalCard(proposal, { canDecide: can })).join("")}</section>`
    : ""}
    ${changesCard(data.changes, { canAct: can }) || `<section class="card"><p class="empty">${esc(t("No changes yet."))}</p></section>`}
    ${lintCard(data.warnings, data.editorial, { canUndo: can })}`;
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

function notesBlock(article) {
  const notes = article.notes || [];
  return `<section class="card" aria-labelledby="kb-notes" data-notes>
    <h2 id="kb-notes">${esc(t("Notes"))}</h2>
    ${notes.length
    ? `<p class="sub">${esc(t("Notes steer how this article applies to you. They add to it and never override a method or a safety rule."))}</p>
      <ul class="kb-list">${notes.map((note) => `<li data-note="${esc(note.id)}"><div class="kb-body">${esc(note.text)}</div>
        <div class="sub">${esc(changeAuthor(note.author))} · ${esc(userDateTime(note.created_at))}</div></li>`).join("")}</ul>`
    : `<p class="empty">${esc(t("No notes on this article."))}</p>`}
    <div data-note-tools></div>
  </section>`;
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
  const ruleLink = (id) => `<a href="#/kb/rules/${encodeURIComponent(id)}">${esc(id)}</a>`;
  body.innerHTML = `
    <p><a href="#/kb/${article.section}">${esc(t("Back to the list"))}</a></p>
    ${changesCard(article.changes, { canAct: !share || share.can_write })}
    ${article.archived ? `<p class="notice info" role="status">${esc(t("This article is archived. It is read-only and your AI coach no longer uses it."))}</p>` : ""}
    <section class="card" data-article aria-labelledby="kb-article-text" data-version="${esc(String(article.version))}">
      <h2 id="kb-article-text">${esc(t("Article"))} ${marks({ custom: article.custom, notes: 0 })}</h2>
      <p class="sub">${gradeChip(article.evidence_grade, gradeLabel(article.evidence_grade))}</p>
      ${article.used_for ? `<p class="sub">${esc(t("Used for"))}: ${esc(article.used_for)}</p>` : ""}
      ${article.supplements_article ? `<p class="sub">${esc(t("Adds to:"))} <a href="${articleHref(article.supplements_article.slug)}">${esc(article.supplements_article.title)}</a></p>` : ""}
      <div class="kb-body">${esc(article.body_md)}</div>
    </section>
    ${notesBlock(article)}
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
  // A push about a change opens this page: its Restore and comment work here (#262).
  bindChangeEntries(body, async () => {
    if (stale() || !view.isConnected) return;
    await renderArticle(view, tab, slug, { stale, share });
  });
}

export async function render(view, { args = [], query, stale, share = null }) {
  const [first = "methods", second] = args;
  if (first === "article" && second) return renderArticle(view, "", second, { stale, share });
  if (first === "search") return renderSearch(view, { query, stale });
  if (["methods", "workouts", "articles"].includes(first)) {
    if (second) return renderArticle(view, first, second, { stale, share });
    return renderList(view, first, { query, stale });
  }
  if (first === "rules") return renderRules(view, args, { stale });
  if (first === "sources") return renderSources(view, { stale });
  if (first === "changes") return renderChanges(view, { stale, share });
  return renderList(view, "methods", { query, stale });
}
