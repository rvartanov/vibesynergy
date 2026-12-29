// Coach → Coach prompts: the AI coach's own instructions, the routine prompts and how it
// works with your plan and intervals.icu. The knowledge base (methods, workouts, articles,
// rules, sources, changes) has its own section (kb_wiki.js, #331); this file keeps the
// parts both share: the rule editor, the change cards and the article page of a coach text.
// A text here is edited in place and saves at once. Archived articles leave these views.
import { shortText, summarySpan } from "./accordion.js";
import { bindChangeEntries, changeEntryHtml } from "./change_entry.js";
import { linesHtml } from "./kb_diff.js";
import { gradeChip } from "./symbols.js";
import { get, post } from "./api.js";
import { coachShell } from "./coach_tabs.js";
import { esc, userDateTime } from "./format.js";
import { N, t } from "./i18n.js";
import { bindAutosave } from "./settings_autosave.js";

const GRADE = {
  A: N("Strong evidence"),
  B: N("Good evidence"),
  C: N("Some evidence"),
  D: N("Weak evidence"),
};
const STATUS = {
  draft: N("Draft"),
  active: N("In use"),
  archived: N("Archived"),
  retired: N("Archived"),
};
const ERRORS = {
  not_found: N("That change is no longer here."),
  not_pending: N("This change was already decided."),
  stale: N("The text changed since this was suggested. Reject it."),
};
const GROUPS = [
  ["prompts", N("Routine instructions"), N("What your AI coach does in each routine: morning, evening, week review and the note after a workout.")],
  ["method", N("Working method"), N("How your AI coach works with your plan and intervals.icu.")],
];
const STALE_EDIT = N("Your AI coach changed this in the meantime. Reload to see the latest text before you edit.");
const cleanups = new WeakMap();

export function gradeLabel(code) {
  return t(GRADE[code] || code || "");
}

export function statusLabel(code) {
  return t(STATUS[code] || code || "");
}

function proposalName(proposal) {
  const current = proposal.current;
  if (!current) {
    const name = proposal.changes.title || proposal.changes.citation || proposal.target;
    if (proposal.kind === "rule") return t("New rule: {name}", { name: proposal.target });
    if (proposal.kind === "source") return t("New source: {name}", { name });
    return t("New article: {name}", { name });
  }
  if (proposal.kind === "rule") return t("Change to {name}", { name: proposal.target });
  return t("Change to {name}", { name: current.title || current.article_title || proposal.target });
}

function textBlock(label, value) {
  if (!value) return "";
  return `<h3>${esc(label)}</h3><div class="kb-body">${esc(value)}</div>`;
}

const DIFF_FIELDS = { title: N("Title"), body_md: N("Text"), text: N("Text"), citation: N("Citation") };

// The changed lines with a little context, then the full proposed text behind a click.
function proposalDiff(proposal) {
  const changes = proposal.changes || {};
  const parts = (proposal.diff || [])
    .filter((change) => change.type === "text")
    .map((change) => `<h4>${esc(t(DIFF_FIELDS[change.field] || change.field))}</h4>${linesHtml(change.lines)}`);
  const full = changes.text || changes.body_md || changes.citation || "";
  if (full) {
    parts.push(`<details name="kb-proposal-${esc(proposal.id)}" data-full-text><summary>${esc(t("Show the full text"))} ${summarySpan(shortText(full))}</summary><div class="kb-body">${esc(full)}</div></details>`);
  }
  return parts.join("");
}

function proposalBody(proposal) {
  const changes = proposal.changes || {};
  const current = proposal.current || {};
  const next = changes.text || changes.body_md || changes.citation || "";
  const previous = current.text || current.body_md || current.citation || "";
  const lines = [];
  const diffed = Boolean(proposal.current && proposal.diff?.length);
  if (diffed) {
    lines.push(proposalDiff(proposal));
  } else {
    if (next) lines.push(textBlock(t("It would say"), next));
    if (previous && previous !== next) lines.push(textBlock(t("It says now"), previous));
  }
  if (!diffed && changes.title && changes.title !== current.title) {
    lines.push(`<p>${esc(t("Title would be {title}.", { title: changes.title }))}</p>`);
    if (current.title) lines.push(`<p>${esc(t("Title is {title} now.", { title: current.title }))}</p>`);
  }
  const nextGrade = changes.evidence_grade || changes.grade;
  const prevGrade = current.evidence_grade || current.grade;
  if (nextGrade && nextGrade !== prevGrade) {
    lines.push(`<p>${esc(t("Evidence would be {grade}.", { grade: gradeLabel(nextGrade) }))}</p>`);
    if (prevGrade) lines.push(`<p>${esc(t("Evidence is {grade} now.", { grade: gradeLabel(prevGrade) }))}</p>`);
  }
  if (changes.topic && changes.topic !== current.topic) {
    lines.push(`<p>${esc(t("Topic would be {topic}.", { topic: changes.topic }))}</p>`);
  }
  if (changes.status && changes.status !== current.status) {
    lines.push(`<p>${esc(t("Status would be {status}.", { status: statusLabel(changes.status) }))}</p>`);
  }
  if (typeof changes.active === "boolean" && changes.active !== current.active) {
    lines.push(`<p>${esc(changes.active ? t("Turn this on.") : t("Turn this off."))}</p>`);
    if (typeof current.active === "boolean") {
      lines.push(`<p>${esc(current.active ? t("It is on now.") : t("It is off now."))}</p>`);
    }
  }
  if (changes.url) lines.push(`<p><a href="${esc(changes.url)}">${esc(changes.url)}</a></p>`);
  return lines.join("");
}

export function proposalCard(proposal, { canDecide }) {
  return `<article class="kb-proposal">
    <h3>${esc(proposalName(proposal))}</h3>
    ${proposalBody(proposal)}
    <p><strong>${esc(t("Why"))}</strong> ${esc(proposal.rationale)}</p>
    <details name="kb-proposal-${esc(proposal.id)}">
      <summary>${esc(t("Details"))} ${summarySpan(t("Version {version}", { version: proposal.base_version }))}</summary>
      <p class="sub">${esc(t("Version {version}", { version: proposal.base_version }))}</p>
    </details>
    ${canDecide ? `<div class="kb-actions">
      <button class="btn primary" type="button" data-decide="approve" data-id="${esc(proposal.id)}">${esc(t("Approve"))}</button>
      <button class="btn" type="button" data-decide="reject" data-id="${esc(proposal.id)}">${esc(t("Reject"))}</button>
    </div>` : ""}
  </article>`;
}

function articleHref(base, slug) {
  return `#/coach/${base}/${encodeURIComponent(slug)}`;
}

function sourceLine(source) {
  const link = source.url ? ` <a href="${esc(source.url)}">${esc(source.url)}</a>` : "";
  return `<li>${esc(source.citation)}${link}</li>`;
}

// One rule, edited in place: its text and whether the coach uses it. Saves as you type.
function ruleEditor(rule, { level = 3, readOnly = false } = {}) {
  const id = esc(rule.id);
  const heading = `<h${level} class="kb-rule-id">${id}</h${level}>`;
  if (readOnly) {
    return `<article class="kb-rule">${heading}<div class="kb-body">${esc(rule.text)}</div>
      <p class="sub">${gradeChip(rule.grade, gradeLabel(rule.grade))}${rule.active ? "" : ` · ${esc(t("Off"))}`}</p></article>`;
  }
  return `<article class="kb-rule" data-rule="${id}" data-version="${esc(String(rule.version))}">
    ${heading}
    <div class="settings-field settings-wide"><label for="rule-text-${id}">${esc(t("Rule text"))}</label>
      <textarea class="btn" id="rule-text-${id}" name="rule_text" rows="3" maxlength="4000">${esc(rule.text)}</textarea></div>
    <label class="check"><input type="checkbox" name="rule_active"${rule.active ? " checked" : ""}> ${esc(t("Your AI coach uses this rule"))}</label>
    <p class="sub">${gradeChip(rule.grade, gradeLabel(rule.grade))}</p>
    <p class="sub" data-status role="status" aria-live="polite"></p>
  </article>`;
}

function staleHandler(statusEl, reload) {
  return (error) => {
    if (error?.english !== "stale") return false;
    statusEl.classList.add("error-text");
    statusEl.replaceChildren();
    const text = document.createElement("span");
    text.textContent = t(STALE_EDIT);
    const button = document.createElement("button");
    button.type = "button";
    button.className = "btn";
    button.textContent = t("Reload");
    button.addEventListener("click", () => reload());
    statusEl.append(text, document.createTextNode(" "), button);
    return true;
  };
}

function bindRules(root, reload) {
  const unbinds = [];
  for (const card of root.querySelectorAll("[data-rule]")) {
    const statusEl = card.querySelector("[data-status]");
    const saver = bindAutosave(card, {
      statusEl,
      onError: staleHandler(statusEl, reload),
      save: async () => {
        const { data } = await post("knowledge/rule/edit", {
          id: card.dataset.rule,
          expected_version: Number(card.dataset.version),
          text: card.querySelector('[name="rule_text"]').value,
          active: card.querySelector('[name="rule_active"]').checked,
        });
        card.dataset.version = String(data.rule.version);
      },
    });
    unbinds.push(() => saver.unbind());
  }
  return () => unbinds.forEach((unbind) => unbind());
}

// Coach → Coach prompts ------------------------------------------------------------------

export async function renderPrompts(view, { args = [], stale, share = null }) {
  if (args[0]) return renderArticle(view, "prompts", args[0], { stale, share });
  const { data } = await get("knowledge/methods");
  if (stale()) return;
  const body = coachShell(view, "prompts", {
    share,
    intro: share ? "" : t("What your AI coach does and how it works. Change a text here and your AI coach uses it from the next run."),
  });
  paintPrompts(view, body, data, { stale, share });
}

// The coach prompts under Settings → AI coach → Advanced (#463): the same list, in a row.
export async function fillPrompts(body, { stale, share = null }) {
  const { data } = await get("knowledge/methods");
  if (stale() || !body.isConnected) return;
  paintPrompts(body, body, data, { stale, share });
}

// ``owner`` keeps the rule editors' cleanup; ``body`` is where the list goes.
function paintPrompts(owner, body, data, { stale, share }) {
  // The workout method and the plan methods are knowledge base articles (#331).
  const ours = (article) => article.slug !== "workout-method" && !article.slug.endsWith("-plan");
  const h = owner === body ? 3 : 2; // in a row of the settings page, one level below its row
  body.innerHTML = GROUPS.map(([key, label, hint]) => {
    const articles = (data.groups?.[key] || []).filter(ours);
    const empty = key === "prompts" && !share
      ? `<p class="empty">${esc(t("The routine instructions are not here yet."))}</p>
         <button class="btn" type="button" data-seed-prompts>${esc(t("Add the routine instructions"))}</button>
         <p class="sub" data-seed-status role="status" aria-live="polite"></p>`
      : `<p class="empty">${esc(t("Nothing here yet."))}</p>`;
    return `<section class="card" aria-labelledby="methods-${key}">
      <h${h} id="methods-${key}">${esc(t(label))}</h${h}>
      <p class="sub">${esc(t(hint))}</p>
      ${articles.length ? articles.map((article) => methodCard(article, { readOnly: Boolean(share) })).join("") : empty}
    </section>`;
  }).join("");
  cleanups.get(owner)?.();
  if (share) return;
  const refresh = () => (owner === body ? fillPrompts(body, { stale, share }) : renderPrompts(owner, { args: [], stale, share }));
  cleanups.set(owner, bindRules(body, refresh));
  body.querySelector("[data-seed-prompts]")?.addEventListener("click", async (event) => {
    const button = event.currentTarget;
    const status = body.querySelector("[data-seed-status]");
    button.disabled = true;
    status.textContent = t("Saving…");
    try {
      await post("knowledge/seed-prompts");
      if (stale() || !body.isConnected) return;
      await refresh();
      body.querySelector("#methods-prompts")?.setAttribute("tabindex", "-1");
      body.querySelector("#methods-prompts")?.focus();
    } catch {
      if (stale() || !body.isConnected) return;
      button.disabled = false;
      status.textContent = t("Couldn't save. Check your connection and try again.");
    }
  });
}

export function changeAuthor(author) {
  if (author === "user" || author === "portal") return t("You");
  if (author === "client:coach-runner") return t("AI coach");
  return t("Your AI app");
}

// Changes applied without asking you (#236), newest first, each with undo and comment.
export function changesCard(changes, { canAct }) {
  if (!changes?.length) return "";
  return `<section class="card" aria-labelledby="methods-changes" data-methods-changes>
    <h2 id="methods-changes">${esc(t("Recently changed"))}</h2>
    ${canAct ? `<p class="sub">${esc(t("Applied at once because you asked for it, or because it rests on a source, your own data or your settings. You can restore the previous version or leave a comment for your AI coach."))}</p>` : ""}
    ${changes.map((change) => `<article class="kb-change">
      <h3>${esc(t("Knowledge base changed: {title}", { title: change.title }))}</h3>
      <p class="sub">${esc(changeAuthor(change.author))} · ${esc(userDateTime(change.at))}</p>
      ${change.reason ? `<p>${esc(change.reason)}</p>` : ""}
      ${changeEntryHtml(change, { canAct })}
    </article>`).join("")}
  </section>`;
}

function methodCard(article, { readOnly = false } = {}) {
  const rules = article.rules || [];
  const recent = article.recent_change || rules.some((rule) => rule.recent_change);
  const meta = [
    // A routine instruction is not a research claim, so it shows no evidence grade.
    article.topic === "coach-prompts" ? "" : gradeLabel(article.evidence_grade),
    rules.length ? t("Rules: {count}", { count: rules.length }) : "",
    article.sources ? t("Sources: {count}", { count: article.sources }) : "",
    article.updated_at ? t("Changed {when}", { when: userDateTime(article.updated_at) }) : "",
  ].filter(Boolean);
  const mark = recent ? ` <span class="chip info" data-recent-change>${esc(t("Recently changed"))}</span>` : "";
  return `<article class="kb-method">
    <h3><a href="${articleHref("prompts", article.slug)}">${esc(article.title)}</a>${mark}</h3>
    <p class="sub">${esc(meta.join(" · "))}</p>
    ${rules.length ? `<details name="method-rules" data-refresh-key="method-rules-${esc(article.slug)}"><summary>${esc(t("Rules"))} (${rules.length}) ${summarySpan(t("{n} rules", { n: rules.length }))}</summary>
      ${rules.map((rule) => ruleEditor(rule, { level: 4, readOnly })).join("")}
    </details>` : ""}
  </article>`;
}

// One article, in place --------------------------------------------------------------------

// What a shipped article is used for (#467); nothing for the athlete's or the coach's own.
function usedForBlock(usedFor) {
  if (!usedFor) return "";
  return `<details class="collapsible kb-used-for" name="kb-article-used-for"><summary><span>${esc(t("Used for"))}</span> ${summarySpan(shortText(usedFor))}</summary><p class="kb-body">${esc(usedFor)}</p></details>`;
}

async function renderArticle(view, tab, slug, { stale, share }) {
  let reply;
  try {
    reply = await get("knowledge/article", { slug });
  } catch {
    if (stale()) return;
    const body = coachShell(view, tab, { share });
    body.innerHTML = `<div class="notice error" role="alert">${esc(t("That article is no longer here."))}</div>
      <p><a href="#/coach/${tab}">${esc(t("Back to the list"))}</a></p>`;
    return;
  }
  if (stale()) return;
  const article = reply.data;
  const readOnly = Boolean(share);
  const archived = article.status !== "active";
  const body = coachShell(view, tab, { heading: article.title, share });
  const rules = article.rules || [];
  const sources = article.sources || [];
  const reload = () => renderArticle(view, tab, slug, { stale, share });
  const text = readOnly
    ? `<div class="kb-body">${esc(article.body_md)}</div>`
    : `<div class="settings-field settings-wide"><label for="kb-title">${esc(t("Title"))}</label>
        <input class="btn" id="kb-title" name="title" maxlength="200" value="${esc(article.title)}"></div>
      <div class="settings-field settings-wide"><label for="kb-text">${esc(t("Text"))}</label>
        <textarea class="btn kb-editor" id="kb-text" name="body_md" rows="16" maxlength="50000">${esc(article.body_md)}</textarea></div>
      <p class="sub" data-status role="status" aria-live="polite"></p>`;
  body.innerHTML = `
    <p><a href="#/coach/${tab}">${esc(t("Back to the list"))}</a></p>
    ${archived ? `<p class="notice info" role="status">${esc(t("This article is archived. Your coach pages no longer show it."))}</p>` : ""}
    ${changesCard(article.changes, { canAct: !share })}
    <section class="card" data-article aria-labelledby="kb-article-text" data-version="${esc(String(article.version))}">
      <h2 id="kb-article-text">${esc(t("Article"))}</h2>
      <p class="sub">${esc([article.topic, statusLabel(article.status), gradeLabel(article.evidence_grade), t("Changed {when}", { when: userDateTime(article.updated_at) })].join(" · "))}</p>
      ${usedForBlock(article.used_for)}
      ${text}
      ${readOnly ? "" : `<div class="kb-actions">
        <button class="btn" type="button" data-archive>${esc(archived ? t("Bring back") : t("Archive"))}</button>
        <a class="btn" href="#/coach/log?kind=article&amp;target=${encodeURIComponent(slug)}">${esc(t("See all changes"))}</a>
      </div>
      <p class="sub" data-archive-status role="status" aria-live="polite" tabindex="-1"></p>`}
    </section>
    <section class="card" aria-labelledby="kb-rules">
      <h2 id="kb-rules">${esc(t("Rules"))}</h2>
      ${rules.length
        ? rules.map((rule) => ruleEditor(rule, { readOnly })).join("")
        : `<p class="empty">${esc(t("No rules on this article."))}</p>`}
    </section>
    <section class="card" aria-labelledby="kb-sources">
      <h2 id="kb-sources">${esc(t("Sources"))}</h2>
      ${sources.length
        ? `<ul class="kb-list">${sources.map(sourceLine).join("")}</ul>`
        : `<p class="empty">${esc(t("No sources on this article."))}</p>`}
    </section>`;
  // A push about a change opens this page: its Restore and comment work here too (#262).
  bindChangeEntries(body, async () => {
    if (stale() || !view.isConnected) return;
    await reload();
  });
  if (readOnly) return;
  const card = body.querySelector("[data-article]");
  const statusEl = card.querySelector("[data-status]");
  const saver = bindAutosave(card, {
    statusEl,
    onError: staleHandler(statusEl, reload),
    save: async () => {
      const { data } = await post("knowledge/article/edit", {
        slug,
        expected_version: Number(card.dataset.version),
        title: card.querySelector('[name="title"]').value,
        body_md: card.querySelector('[name="body_md"]').value,
      });
      card.dataset.version = String(data.version);
    },
  });
  const unbindRules = bindRules(body, reload);
  cleanups.get(view)?.();
  cleanups.set(view, () => {
    saver.unbind();
    unbindRules();
  });
  card.querySelector("[data-archive]").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    const note = card.querySelector("[data-archive-status]");
    button.disabled = true;
    try {
      await saver.flush();
      const { data } = await post("knowledge/article/edit", {
        slug,
        expected_version: Number(card.dataset.version),
        status: archived ? "active" : "archived",
      });
      if (stale() || !view.isConnected) return;
      card.dataset.version = String(data.version);
      await reload();
      const fresh = view.querySelector("[data-archive-status]");
      if (fresh) {
        fresh.textContent = archived
          ? t("Back in use.")
          : t("Archived. It stays in the change log, and you can bring it back here.");
        fresh.focus();
      }
    } catch (error) {
      if (stale() || !view.isConnected) return;
      button.disabled = false;
      if (!staleHandler(note, reload)(error)) note.textContent = t("Couldn't save. Check your connection and try again.");
    }
  });
}

export function bindDecisions(view, stale, refresh) {
  const status = view.querySelector("#kb-status");
  for (const button of view.querySelectorAll("[data-decide]")) {
    button.addEventListener("click", async () => {
      const action = button.dataset.decide;
      const id = button.dataset.id;
      for (const control of view.querySelectorAll("[data-decide]")) control.disabled = true;
      try {
        await post(`knowledge/proposal/${action}`, { id });
        if (stale() || !view.isConnected) return;
        await refresh();
        const note = view.querySelector("#kb-status");
        if (note) {
          note.hidden = false;
          note.className = "notice";
          note.textContent = action === "approve" ? t("Approved") : t("Rejected");
        }
      } catch (error) {
        if (stale() || !view.isConnected) return;
        for (const control of view.querySelectorAll("[data-decide]")) control.disabled = false;
        status.hidden = false;
        status.className = "notice error";
        status.setAttribute("role", "alert");
        status.tabIndex = -1;
        status.textContent = t(ERRORS[error.english] || N("Could not save that decision."));
        status.focus();
      }
    });
  }
}
