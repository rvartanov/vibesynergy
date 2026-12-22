// Settings → AI coach → Advanced: the weekly look back at the AI coach's own tasks (#61).
// The server counts (query/harness_audit.py); here each finding becomes one plain sentence.
import { esc, metricLabel, number, userDate } from "./format.js";
import { t } from "./i18n.js";

// A light task costs less than a cent a time: more decimals, never $0.00.
const dollars = (value) => `$${number(value, value < 0.1 ? 4 : 2)}`;

const SENTENCES = {
  task_missed: (f, task) => t("Days that {task} did not come: {n}.", { task, n: number(f.n) }),
  task_failed: (f, task) => t("{task}: did not finish {n} of {total} times.", { task, n: number(f.n), total: number(f.total) }),
  contract_broken: (f, task) => t("{task}: did not meet the requirements {n} of {total} times.", { task, n: number(f.n), total: number(f.total) }),
  budget_stopped: (f, task) => t("{task}: stopped by the monthly limit {n} of {total} times.", { task, n: number(f.n), total: number(f.total) }),
  cost_up: (f, task) => t("{task}: costs {cost} a time now, against {before} in the weeks before.", { task, cost: dollars(f.cost), before: dollars(f.before) }),
  proposal_waiting: (f) => t("Proposals waiting for your answer for more than {days} days: {n}.", { days: number(f.days), n: number(f.n) }),
  rule_not_in_use: (f) => t("Coaching rules your AI coach named that are not in use: {n}.", { n: number(f.n) }),
  prediction_drift: (f) => t("Your AI coach's predictions of {metric} are further off than before.", { metric: f.label ? t(f.label) : metricLabel(f.metric) }),
};

/** The last audit as a short list; nothing before the first one. `taskName` names a task. */
export function auditHtml(audit, taskName) {
  if (!audit) return "";
  const lines = (audit.findings || [])
    .filter((f) => SENTENCES[f.rule])
    .map((f) => {
      const link = f.rule === "proposal_waiting" ? ` <a href="#/inbox">${esc(t("Waiting for you"))}</a>` : "";
      return `<li data-audit-rule="${esc(f.rule)}">${esc(SENTENCES[f.rule](f, f.task ? taskName(f.task) : ""))}${link}</li>`;
    });
  const body = lines.length ? `<ul>${lines.join("")}</ul>` : `<p>${esc(t("Everything ran as it should."))}</p>`;
  return `<section data-harness-audit aria-labelledby="harness-audit-title">
    <h3 class="settings-subhead" id="harness-audit-title">${esc(t("Weekly check of your AI coach"))}</h3>
    <p class="sub">${esc(`${userDate(audit.from)} – ${userDate(audit.to)}`)}</p>${body}</section>`;
}
