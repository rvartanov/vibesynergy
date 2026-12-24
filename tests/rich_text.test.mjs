// Coach and plan text as an ordered card (#501): escape first, then the small markdown
// subset and the plain tokens; text without structure stays paragraphs.
import assert from "node:assert/strict";
import test from "node:test";

import { coachTextHtml, isStructured, parseRich, richSummary, richTextHtml } from "../src/vibesynergy/portal/static/js/rich_text.js";

const WEEK = `# Adjusted base week
Easy build-up; Tuesday is the busy day.

## Totals
- Bike 5h
- Run 3h50
- Swim 25'

## Per day
### Tue
- Strength 40' early
- Run group session 1h30
  - Z1-Z2, easy
### Sun
- Run long run 1h30

## Watch out
- Tired? Drop the Tuesday blocks.
! No hard swim sets.

## Next
- Review at the end of the week.`;

test("escapes everything the coach wrote before it is markup", () => {
  const html = richTextHtml('# <img src=x onerror=alert(1)>\nLead <script>alert(1)</script>\n\n## <b>Head</b>\n- **<i>bold</i>** & "q"');
  assert.ok(!/<(img|script|b|i)[\s>]/.test(html), html);
  assert.match(html, /&lt;img src=x onerror=alert\(1\)&gt;/);
  assert.match(html, /&lt;script&gt;/);
  assert.match(html, /<strong>&lt;i&gt;bold&lt;\/i&gt;<\/strong> &amp; &quot;q&quot;/);
  assert.ok(!richTextHtml("[x](javascript:alert(1))").includes("<a"), "links are not part of the subset");
});

test("a structured text is blocks: title, lead, sections, one block per day", () => {
  const html = richTextHtml(WEEK, { collapse: false });
  assert.match(html, /rt-title/);
  assert.match(html, /rt-lead/);
  assert.equal((html.match(/rt-daily/g) || []).length, 2);
  assert.equal((html.match(/class="rt-block rt-section/g) || []).length, 6);
  // one sport per line, each with its icon
  assert.equal((html.match(/data-sport="bike"/g) || []).length, 1);
  assert.match(html, /data-sport="run"[\s\S]*Run<\/span> <span class="rt-dur">3h50/);
  // the detail of a line is one level further, with the zone badge
  assert.match(html, /data-depth="1">[^<]*<span class="zone-badge">/);
  // days are chips
  assert.match(html, /<h5 class="rt-head"><span class="rt-day">Tue<\/span>/);
});

test("warnings sit in their own block with the warning icon and an accessible name", () => {
  const html = richTextHtml(WEEK);
  const watch = /<section class="rt-block rt-section rt-watch">([\s\S]*?)<\/section>/.exec(html)[1];
  assert.equal((watch.match(/rt-warn-icon/g) || []).length, 2);
  assert.match(watch, /role="img" aria-label="Watch out"/);
  assert.ok(watch.replace(/<[^>]+>/g, "").includes("No hard swim sets."));
});

test("longer texts keep the first section and the warnings in view, the rest behind More", () => {
  const html = richTextHtml(WEEK);
  const more = /<details class="collapsible rt-more" name="rt-more-\d+">([\s\S]*)<\/details>/.exec(html);
  assert.ok(more);
  assert.match(more[1], /Per day/);
  assert.match(more[1], /Next/);
  assert.ok(!/Per day/.test(html.slice(0, more.index)));
  assert.ok(html.slice(0, more.index).includes("Totals"));
  assert.ok(html.slice(0, more.index).includes("rt-watch"));
});

test("unknown or old prose stays as paragraphs, nothing is dropped", () => {
  const html = richTextHtml("Focus: easy week. Run 52' Thu.\nSecond line.\n\nSecond paragraph.");
  assert.match(html, /rt-plain/);
  assert.equal((html.match(/<p class="rt-p">/g) || []).length, 2);
  assert.match(html, /Second line\./);
  assert.match(html, /<span class="rt-dur">52&#39;<\/span>/);
  assert.equal(richTextHtml("   "), "");
});

test("tokens: zones, sports, weekdays and durations", () => {
  const html = richTextHtml("Run Z2 on Wed, then sat down for 1h30 and 25 min.");
  assert.match(html, /zone-badge/);
  assert.match(html, /<span class="rt-day">Wed<\/span>/);
  assert.ok(!/rt-day">sat/.test(html));
  assert.match(html, /<span class="rt-dur">1h30<\/span>/);
  assert.match(html, /<span class="rt-dur">25 min<\/span>/);
  assert.match(richTextHtml("Zwemmen en fietsen"), /data-sport="swim"[\s\S]*data-sport="bike"/);
});

test("parse and summary", () => {
  assert.equal(parseRich(WEEK).title, "Adjusted base week");
  assert.equal(richSummary(WEEK), "Adjusted base week");
  assert.equal(richSummary("**Easy** week.\nMore."), "Easy week.");
  assert.equal(richSummary("## Totals\n- x"), "Totals");
});

test("the example in the writing-style article renders as the card it describes", async () => {
  const { readFileSync } = await import("node:fs");
  const article = readFileSync(new URL("../docs/kb/coach-writing-style.md", import.meta.url), "utf8");
  const example = /```\n([\s\S]*?)```/.exec(article)[1];
  const doc = parseRich(example);
  assert.equal(doc.title.split(" ").length <= 8, true);
  assert.deepEqual(doc.sections.filter((s) => s.level === 2).map((s) => s.head), ["Totalen", "Per dag", "Let op", "Daarna"]);
  assert.deepEqual(doc.sections.filter((s) => s.level === 3).map((s) => s.head), ["Di", "Do", "Zo"]);
  const html = richTextHtml(example, { collapse: false });
  assert.equal((html.match(/rt-daily/g) || []).length, 3);
  assert.equal((html.match(/rt-warn-icon/g) || []).length, 2);
  assert.match(html, /<h5 class="rt-head"><span class="rt-day">Di<\/span>/);
});

test("a surface keeps its paragraph for plain text and shows the card for structured text", () => {
  assert.equal(coachTextHtml("Rest <b>today</b>.", { cls: "verdict-advice", attrs: "data-dash-main" }), '<p class="verdict-advice" data-dash-main>Rest &lt;b&gt;today&lt;/b&gt;.</p>');
  const card = coachTextHtml("# Rest day\nTake it easy.\n\n## Watch out\n! Sore knee.", { cls: "verdict-advice", card: "advice-rich", attrs: "data-dash-main" });
  assert.match(card, /^<div class="advice-rich" data-dash-main><div class="rich-text">/);
  assert.match(card, /rt-watch/);
  assert.equal(isStructured("Just words. - not a bullet"), false);
  assert.equal(isStructured("- a bullet"), true);
});

test("a list in the lead stays below the sentence it belongs to", () => {
  const html = richTextHtml("**First day:**\n- one\n- two\n\n**Second day:**\n- three\n\nThe end.");
  const words = html.replace(/<[^>]+>/g, "|").split("|").filter((x) => x.trim());
  assert.deepEqual(words, ["First day:", "one", "two", "Second day:", "three", "The end."]);
  assert.equal((html.match(/<ul/g) || []).length, 2);
});
