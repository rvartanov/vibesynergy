// The internal review of the season plan (Build a plan): several AI models judge the plan apart
// from each other and one brings it together (coach_runner/plan_panel.py). A closed row says how
// it stands; open it has the conclusion, the points with their week, and "Have it reviewed".
// It changes nothing: what has to change comes as one proposal under Waiting for you.
import { summarySpan } from "./accordion.js";
import { get, post } from "./api.js";
import { esc, longDate, userDateTime } from "./format.js";
import { N, t } from "./i18n.js";

const POLL_MS = 5000;
const VERDICTS = {
  good: N("Good as it is"),
  look: N("Good, with points to look at"),
  adjust: N("Something has to change"),
};
const JUDGES = { panel_goal: N("Goal"), panel_safety: N("Responsible"), panel_method: N("Method and wishes") };
const judgeNames = (ids) => (ids || []).map((id) => t(JUDGES[id] || id)).join(" · ");

/** The closed row's line. */
export function panelLine(panel) {
  if (panel.running) return t("The judges are looking…");
  if (panel.failed) return t("The last review did not succeed");
  if (!panel.outcome) return t("Not reviewed yet");
  return panel.outcome.changed ? t("Your plan changed after the review") : t(VERDICTS[panel.outcome.verdict]);
}

function pointHtml(point) {
  const where = point.date ? longDate(point.date) : "";
  const place = point.name ? `${point.name}, ${where}` : t("The week of {day}", { day: where });
  const done = point.open ? "" : ` <span class="chip">${esc(t("No longer applies"))}</span>`;
  return `<li><strong>${esc(place)}</strong>${done}<br>${esc(point.found)} ${esc(point.fix)}<br><span class="sub">${esc(judgeNames(point.by))}</span></li>`;
}

function pointsHtml(title, points) {
  return points.length ? `<h3>${esc(t(title))}</h3><ul>${points.map(pointHtml).join("")}</ul>` : "";
}

function outcomeHtml(found, proposes) {
  if (!found) return "";
  const problems = found.points.filter((p) => p.level === "problem");
  const looks = found.points.filter((p) => p.level !== "problem");
  return `<p><strong>${esc(t(VERDICTS[found.verdict]))}</strong>${found.summary ? `<br>${esc(found.summary)}` : ""}</p>
    ${found.changed ? `<p class="sub">${esc(t("Your plan changed after this review."))}</p>` : ""}
    ${pointsHtml(N("What has to change"), problems)}
    ${problems.length ? `<p class="sub">${esc(t(proposes ? N("Your AI coach makes one proposal of this, usually in the evening, under Waiting for you. Your plan changes only when you say yes.") : N("Your plan stays as it is. Discuss it with your AI coach in the chat, or switch on Plan revision to get a proposal.")))}</p>` : ""}
    ${pointsHtml(N("Worth a look"), looks)}
    ${found.differ.length ? `<h3>${esc(t("Where the judges disagree"))}</h3><ul>${found.differ.map((d) => `<li>${esc(d)}</li>`).join("")}</ul>` : ""}
    ${found.dropped.length ? `<h3>${esc(t("Left out by the chair"))}</h3><ul>${found.dropped.map((d) => `<li>${esc(d.found)}<br><span class="sub">${esc(judgeNames(d.by))} · ${esc(t("Why left out: {why}", { why: d.why }))}</span></li>`).join("")}</ul>` : ""}
    <p class="sub">${esc(t("Reviewed {when} by: {judges}", { when: userDateTime(found.at), judges: judgeNames(found.judges) }))}${found.missing.length ? ` ${esc(t("Did not answer: {judges}", { judges: judgeNames(found.missing) }))}` : ""}</p>`;
}

export function panelHtml(panel, open) {
  const blocked = panel.running || panel.blocked;
  const why = panel.reason ? t(panel.reason) : "";
  const link = ["off", "models"].includes(panel.blocked) ? ` <a href="#/coach/settings">${esc(t("Open the settings"))}</a>` : "";
  // What it says comes first; how it works stands above it only while there is nothing to say.
  const about = `<p class="sub">${esc(t("Several AI models look at your whole plan apart from each other: does it reach your goal, is it responsible, and does it follow your method and wishes. They can miss the same thing, so it is no guarantee."))}</p>`;
  return `<details class="collapsible card" name="builder-more" data-panel${open ? " open" : ""}>
    <summary><h2>${esc(t("Internal review"))}</h2> ${summarySpan(panelLine(panel))}</summary>
    ${panel.outcome ? "" : about}
    <div role="status" data-panel-status>${panel.running ? `<p>${esc(t("The judges are looking. This takes a few minutes; you can leave this page."))}</p>` : panel.failed ? `<p>${esc(t("The last review did not succeed. You can try it again."))}</p>` : ""}</div>
    ${outcomeHtml(panel.outcome, panel.proposes)}
    <button class="btn" type="button" data-panel-start${blocked ? " disabled" : ""}${why ? ' aria-describedby="panel-why"' : ""}>${esc(t("Have it reviewed"))}</button>
    ${why ? `<p class="sub" id="panel-why">${esc(why)}${link}</p>` : `<p class="sub">${esc(t("One review is {n} AI calls and counts toward the monthly limit.", { n: panel.asks }))}</p>`}
    ${panel.outcome ? about : ""}
    <p class="notice error" role="alert" data-panel-error hidden></p>
  </details>`;
}

export async function mountPanel(host, { stale, open = false }) {
  let timer = null;
  const gone = () => stale() || !host.isConnected;
  const draw = (panel) => {
    if (gone()) return;
    const was = host.querySelector("[data-panel]");
    const focused = host.contains(document.activeElement);
    host.innerHTML = panelHtml(panel, was ? was.open : open);
    if (focused) host.querySelector("summary")?.focus({ preventScroll: true });
    clearTimeout(timer);
    if (panel.running) timer = setTimeout(load, POLL_MS);
  };
  async function load() {
    if (gone()) return;
    try {
      const { panel } = (await get("plan/panel")).data;
      // Nothing new while it runs: what you read or focus stays as it is.
      if (panel.running && host.querySelector("[data-panel-start]")?.disabled) timer = setTimeout(load, POLL_MS);
      else draw(panel);
    } catch {
      if (host.firstChild) timer = setTimeout(load, POLL_MS * 4); // the row that stands, stays
    }
  }
  host.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-panel-start]");
    if (!button || button.disabled) return;
    button.disabled = true;
    try {
      draw((await post("plan/panel", {})).data.panel);
    } catch (error) {
      if (gone()) return;
      button.disabled = false;
      const line = host.querySelector("[data-panel-error]");
      line.textContent = t(error.message || "This could not be saved. Try again.");
      line.hidden = false;
    }
  });
  await load();
}
