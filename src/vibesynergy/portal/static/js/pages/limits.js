// Health → Complaints → Limits (#332). A complaint starts, is followed and ends; a limit is
// something you train around for longer ("no jumping while my knee is sore"). One free text
// in your own words is the limit; VibeSynergy shows what it understood from it under the
// text, and you correct it by changing the wording. Every change is kept (old and new
// text, who, when, the plan revision it caused); an ended limit stays, folded away. A
// pause of a whole sport read from the words waits for one tap (Confirm the pause). A
// share link with write access writes limits too; the history names the link.
// Each limit is one closed row (one open at a time, #334); open, it shows the text, how it
// was understood, a form to change the wording, one to end it, and its history.
// Nothing saves while you type; a save redraws the page with that limit open.
import { esc, longDate, userDateTime } from "../format.js";
import { t } from "../i18n.js";
import { sportLabel } from "../symbols.js";

const ACTIONS = {
  add: "Added",
  change: "Wording changed",
  reading: "Reading corrected",
  confirm: "Sport pause confirmed",
  undo: "Undone with its plan revision",
  end: "Ended",
  from_memory: "Moved from coach memory",
};

export const limitFormId = (item) => `limit-${String(item.id).replace(/[^a-zA-Z0-9_-]/g, "-")}`;

// Who made a change, in plain words: you in the portal, an AI app, the AI coach, the CLI.
function who(author, name) {
  const a = String(author || "");
  if (a === "portal") return t("you, in the portal");
  if (a === "client:coach-runner") return t("the AI coach");
  if (a === "cli") return t("the command line");
  if (a.startsWith("share:")) return name ? t("share link {name}", { name }) : t("a share link");
  if (a.startsWith("client:") || a.startsWith("pat:")) return name || t("an AI app");
  return a;
}

function summaryLine(item) {
  if (item.status === "ended") return t("ended on {date}", { date: longDate(item.ended_on) });
  const parts = [item.understood];
  if (item.past_until) parts.unshift(t("end date passed"));
  else if (item.review_due) parts.unshift(t("time to review"));
  return parts.join(" · ");
}

function historyHtml(item) {
  const rows = (item.history || []).map((h) => {
    const what = t(ACTIONS[h.action] || h.action);
    const words = h.action === "change"
      ? `<span class="limit-old">“${esc(h.old_text)}”</span> → “${esc(h.new_text)}”`
      : h.action === "end" ? esc(h.reason || "") : `“${esc(h.new_text || "")}”`;
    const plan = h.revision
      ? ` · <a href="#/planning/builder?revision=${encodeURIComponent(h.revision)}">${esc(t("plan revision {n}", { n: h.revision }))}</a>`
      : "";
    return `<li><span class="sub">${esc(userDateTime(h.at))} · ${esc(who(h.author, h.author_name))}${plan}</span><br><b>${esc(what)}</b>${words ? `: ${words}` : ""}</li>`;
  }).join("");
  return `<details class="collapsible limit-history" name="limit-history"><summary>${esc(t("History ({n})", { n: (item.history || []).length }))}</summary><ol class="plain limit-history-list">${rows}</ol></details>`;
}

export function limitItemHtml(item, { canWrite, open = false }) {
  const id = limitFormId(item);
  const active = item.status === "active";
  const readBy = item.read_by === "ai" ? t("read by the AI coach") : t("read by VibeSynergy");
  const facts = [t("since {date}", { date: longDate(item.started_on) })];
  if (item.ended_on) facts.push(t("ended on {date}", { date: longDate(item.ended_on) }));
  if (item.end_reason) facts.push(item.end_reason);
  const suggested = item.reading?.suggested_sports || [];
  const confirm = canWrite && active && suggested.length
    ? `<form data-dirty-key="${esc(id)}-confirm" class="limit-confirm" data-limit-confirm>
        <p class="notice info">${esc(t("Do you want to skip these sports for now: {sports}? Confirm it; until then those sessions stay in your plan.", { sports: suggested.map((s) => sportLabel(s).toLowerCase()).join(", ") }))}</p>
        <p class="actions"><button class="btn" type="submit">${esc(t("Confirm the pause"))}</button></p>
      </form>`
    : "";
  const notices = [
    item.past_until ? `<p class="notice warning">${esc(t("Its end date has passed, so the plan no longer follows it. End it, or change the wording to extend it."))}</p>` : "",
    item.review_due && !item.past_until ? `<p class="notice info">${esc(t("Time to review this limit: end it, or change it."))}</p>` : "",
  ].join("");
  const edit = canWrite && active
    ? `<form class="limit-edit" data-limit-edit data-keep data-dirty-key="${esc(id)}">
        <label for="${id}-text">${esc(t("Change the wording"))}</label>
        <textarea class="btn wide" id="${id}-text" name="text" rows="3" maxlength="1000" required>${esc(item.text)}</textarea>
        <p class="actions"><button class="btn primary" type="submit">${esc(t("Save"))}</button>
          <span class="sub" role="status" aria-live="polite" data-limit-status></span></p>
      </form>
      <form class="limit-end" data-limit-end data-keep data-dirty-key="${esc(id)}-end">
        <label for="${id}-reason">${esc(item.reading?.kind === "advised" ? t("Who cleared it, or “my own decision”") : t("Why does this limit end? (optional)"))}</label>
        <input class="btn wide" id="${id}-reason" name="reason" maxlength="500"${item.reading?.kind === "advised" ? " required" : ""}>
        <p class="actions"><button class="btn" type="submit">${esc(t("End this limit"))}</button></p>
      </form>`
    : "";
  return `<li class="limit-item" data-limit-id="${esc(item.id)}">
    <details class="collapsible gear-row limit-row" name="${active ? "limits" : "limits-ended"}" data-limit-row${open ? " open" : ""}>
      <summary><span class="gear-what"><span class="gear-name limit-name">${esc(item.text)}</span>
        <span class="sub" data-limit-summary>${esc(summaryLine(item))}</span></span></summary>
      <div class="gear-panel">
        <p class="limit-understood"><b>${esc(t("Understood as:"))}</b> ${esc(item.understood)} <span class="sub">(${esc(readBy)})</span></p>
        <p class="sub">${esc(facts.join(" · "))}</p>
        ${confirm}${notices}${edit}${historyHtml(item)}
      </div>
    </details>
  </li>`;
}

export function limitsHtml(limits, { canWrite, openId }) {
  const active = limits.filter((l) => l.status === "active");
  const ended = limits.filter((l) => l.status !== "active");
  const list = (items) => `<ul class="plain gear-list limit-list">${items.map((l) => limitItemHtml(l, { canWrite, open: l.id === openId })).join("")}</ul>`;
  const add = canWrite
    ? `<form class="limit-add" data-limit-add data-keep data-dirty-key="limit-add">
        <label for="limit-add-text">${esc(t("A new limit, in your own words"))}</label>
        <textarea class="btn wide" id="limit-add-text" name="text" rows="2" maxlength="1000" required placeholder="${esc(t("e.g. no jumping while my knee is sore"))}"></textarea>
        <p class="actions"><button class="btn primary" type="submit">${esc(t("Add limit"))}</button>
          <span class="sub" role="status" aria-live="polite" data-limit-add-status></span></p>
      </form>`
    : "";
  return `<section class="card limits" aria-labelledby="limits-title"><h2 id="limits-title">${esc(t("Limits ({n})", { n: active.length }))}</h2>
    <p class="sub">${esc(t("A complaint goes away; a limit stays longer, such as a sensitive knee. Write down what you cannot or do not want to do. Your plan leaves it out."))}</p>
    ${add}
    <p class="sub" role="status" aria-live="polite" data-limits-status></p>
    ${active.length ? list(active) : `<p class="empty">${esc(t("No limits."))}</p>`}
    ${ended.length ? `<details class="collapsible limits-ended"${ended.some((l) => l.id === openId) ? " open" : ""}><summary>${esc(t("Ended ({n})", { n: ended.length }))}</summary>${list(ended)}</details>` : ""}
  </section>`;
}

// Saves: add, change the wording, end. Each redraws the page with that limit open.
export function bindLimits(view, { post, rerender, dropForm, keepKey, language }) {
  const say = (el, text, error = false) => {
    if (!el) return;
    el.classList.toggle("error-text", error);
    el.textContent = text;
  };
  const add = view.querySelector("[data-limit-add]");
  add?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const status = add.querySelector("[data-limit-add-status]");
    const text = String(new FormData(add).get("text") || "").trim();
    if (!text) return;
    say(status, t("Saving…"));
    try {
      const reply = await post(`diary/limit?lang=${language()}`, { text });
      dropForm(keepKey, "limit-add");
      await rerender(reply.data.id, [t("Added. Understood as: {what}", { what: reply.data.understood }), ...(reply.data.warnings || [])].join(" "));
    } catch (error) {
      say(status, t("Not saved: {error}", { error: error.message }), true);
    }
  });
  for (const li of view.querySelectorAll(".limit-item")) {
    const id = li.dataset.limitId;
    const edit = li.querySelector("[data-limit-edit]");
    const status = li.querySelector("[data-limit-status]");
    edit?.addEventListener("submit", async (event) => {
      event.preventDefault();
      const text = String(new FormData(edit).get("text") || "").trim();
      if (!text) return;
      say(status, t("Saving…"));
      try {
        const reply = await post(`diary/limit/${encodeURIComponent(id)}?lang=${language()}`, { action: "change", text });
        dropForm(keepKey, edit.dataset.dirtyKey);
        await rerender(id, [t("Saved. Understood as: {what}", { what: reply.data.understood }), ...(reply.data.warnings || [])].join(" "));
      } catch (error) {
        say(status, t("Not saved: {error}", { error: error.message }), true);
      }
    });
    const confirm = li.querySelector("[data-limit-confirm]");
    confirm?.addEventListener("submit", async (event) => {
      event.preventDefault();
      say(status, t("Saving…"));
      try {
        const reply = await post(`diary/limit/${encodeURIComponent(id)}?lang=${language()}`, { action: "confirm" });
        await rerender(id, [t("Saved. Understood as: {what}", { what: reply.data.understood }), ...(reply.data.warnings || [])].join(" "));
      } catch (error) {
        say(status, t("Not saved: {error}", { error: error.message }), true);
      }
    });
    const end = li.querySelector("[data-limit-end]");
    end?.addEventListener("submit", async (event) => {
      event.preventDefault();
      const reason = String(new FormData(end).get("reason") || "").trim() || null;
      say(status, t("Saving…"));
      try {
        await post(`diary/limit/${encodeURIComponent(id)}?lang=${language()}`, { action: "end", reason });
        dropForm(keepKey, end.dataset.dirtyKey);
        await rerender(id, t("Ended. It stays in the history."));
      } catch (error) {
        say(status, t("Not saved: {error}", { error: error.message }), true);
      }
    });
  }
}
