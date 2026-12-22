// #61: the weekly look back at the AI coach's tasks, in plain sentences.
import assert from "node:assert/strict";
import test from "node:test";

import { auditHtml } from "../src/vibesynergy/portal/static/js/harness_audit.js";

const name = (id) => ({ morning: "Morning advice" })[id] || id;
const audit = (findings) => ({ week: "2026-W45", from: "2026-11-02", to: "2026-11-08", tasks: [], findings });

test("nothing shows before the first check", () => {
  assert.equal(auditHtml(null, name), "");
});

test("a week without findings says so, with its dates", () => {
  const html = auditHtml(audit([]), name);
  assert.match(html, /Everything ran as it should/);
  assert.match(html, /02-11-2026 – 08-11-2026/);
});

test("each finding is a sentence without internal names", () => {
  const html = auditHtml(audit([
    { rule: "task_failed", task: "morning", n: 2, total: 7, evidence: "ZZZ" },
    { rule: "cost_up", task: "morning", cost: 0.3, before: 0.1 },
    { rule: "rule_not_in_use", n: 1, evidence: "ABC-1" },
    { rule: "proposal_waiting", n: 3, days: 3 },
    { rule: "something_new" },
  ]), name);
  assert.match(html, /Morning advice: did not finish 2 of 7 times\./);
  assert.match(html, /costs \$0[.,]30 a time now/);
  assert.match(html, /href="#\/inbox"/);
  assert.doesNotMatch(html, /ZZZ|ABC-1|something_new/);
  assert.equal(html.match(/<li/g).length, 4);
});

test("a light task's cost is never shown as nothing", () => {
  const html = auditHtml(audit([{ rule: "cost_up", task: "reply", cost: 0.006, before: 0.003 }]), name);
  assert.match(html, /\$0[.,]0060 a time now, against \$0[.,]0030/);
});
