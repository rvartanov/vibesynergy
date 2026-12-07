// A plan revision in progress, live (#267). After Doorvoeren the season is revised in three
// steps: the plan builder, then the AI coach's fine-tuning, then the copy to intervals.icu
// and from there Garmin. One small line says where it is, "Revising the plan… (step 2 of 3:
// the AI coach is fine-tuning)", next to "Data from … · Refresh" in the header, on the plan
// pages and in the builder. It ends with "Plan revised" and a link to the revision, for a
// few minutes. One poll serves every line: every few seconds while a revision runs, every
// half minute otherwise, never while the page is hidden. The header line is the polite live
// region; the others are the same text without announcing it twice.
import { get } from "./api.js";
import { esc, userTime } from "./format.js";
import { N, t } from "./i18n.js";

const PHASES = {
  builder: N("the plan builder rebuilds the season"),
  coach: N("the AI coach is fine-tuning"),
  mirror: N("copying to intervals.icu and Garmin"),
};
const RUNNING_MS = 3000;
const IDLE_MS = 30000;

let progress = null;
let timer = null;
let off = false; // a shared view, or the route is not there: no more polling
let failures = 0;
let loading = null;
const lines = new Set();

/** The season view with this revision's weeks (``plan_revision.season_link``). */
export function revisionHref(n) {
  return `#/planning/season?revision=${encodeURIComponent(String(n))}`;
}

/** The line for a progress (``replan.progress``): ``{text, link}``, or null when idle. */
export function progressLine(p) {
  if (!p || p.state === "idle") return null;
  const held = p.held ? ` ${t("{n} change(s) wait for it.", { n: p.held })}` : "";
  if (p.state === "running") {
    let text = t("Revising the plan… (step {n} of {total}: {phase})", {
      n: p.step,
      total: p.steps,
      phase: t(PHASES[p.phase] || p.phase || ""),
    });
    if (p.stopping) text += ` ${t("It stops for your newer change.")}`;
    return { text: text + held, link: null };
  }
  const link = p.revision ? { href: revisionHref(p.revision), text: t("Revision {n}", { n: p.revision }) } : null;
  if (p.outcome === "interrupted") return { text: t("Plan revised; the fine-tuning was interrupted.") + held, link };
  if (p.outcome === "failed") {
    return { text: (p.revision ? t("Plan revised; your AI coach could not fine-tune it.") : t("Revising the plan did not work.")) + held, link };
  }
  if (!p.revision) return { text: t("Plan checked: nothing needed to change.") + held, link: null };
  return { text: t("Plan revised") + held, link };
}

/** The notice for a second Doorvoeren while one runs: "Er loopt al een herziening (gestart
 * om 14:05)". */
export function runningTitle(p) {
  return p?.started_at ? t("A revision is already running (started at {time})", { time: userTime(p.started_at) }) : t("A revision is already running");
}

function draw(el) {
  const line = progressLine(progress);
  // The live line stays in place (empty while idle), so a change is announced.
  if (!el.hasAttribute("aria-live")) el.hidden = !line;
  el.classList.toggle("is-idle", !line);
  const html = line
    ? `${esc(line.text)}${line.link ? ` <a href="${esc(line.link.href)}">${esc(line.link.text)}</a>` : ""}`
    : "";
  const box = el.querySelector("[data-revision-text]");
  if (box.innerHTML !== html) box.innerHTML = html;
  el.toggleAttribute("aria-busy", progress?.state === "running");
}

function schedule() {
  clearTimeout(timer);
  if (off || !lines.size) return;
  timer = setTimeout(load, progress?.state === "running" ? RUNNING_MS : IDLE_MS);
}

async function load() {
  if (off) return;
  if (document.hidden) return schedule();
  if (!loading) {
    loading = (async () => {
      try {
        const reply = await get("plan/revision-status");
        progress = reply.data.progress || null;
        failures = 0;
      } catch {
        failures += 1;
        if (failures >= 3) off = true; // a shared view cannot read it; never a busy loop
      } finally {
        loading = null;
      }
    })();
  }
  await loading;
  for (const el of [...lines]) {
    if (!el.isConnected) lines.delete(el);
    else draw(el);
  }
  schedule();
}

/** Ask now (after Doorvoeren), instead of waiting for the next poll. */
export function refreshRevisionStatus() {
  return load();
}

/**
 * Show the line in ``el`` (it is hidden while nothing runs). ``live``: this one is the
 * polite status for screen readers (the header's).
 */
export function mountRevisionStatus(el, { live = false } = {}) {
  if (!el) return;
  el.classList.add("revision-status");
  el.innerHTML = `<span data-revision-text></span>`;
  if (live) {
    el.setAttribute("role", "status");
    el.setAttribute("aria-live", "polite");
  }
  lines.add(el);
  draw(el);
  load();
}

if (typeof document !== "undefined") {
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && lines.size) load();
  });
}
