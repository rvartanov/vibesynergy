# Synergy method: design

The Synergy method is VibeSynergy's own training method: one evidence-based method whose
parameters the AI coach sets per athlete from a short chat and from the athlete's data, and
moves as the athlete changes. It is a knowledge-base (KB) method article, not new code in the
builder. This document is the design (issue 799) that the build steps at the end follow.

## 1. Purpose

Published methods (Friel, Daniels, polarised, ...) each fix one answer to questions that
depend on the athlete: how many hours, how much intensity, how hard a week, how long a
recovery. Choosing one method asks the athlete to know which book fits them. The Synergy
method turns those answers into parameters of one method. Goal, sport(s), age, training
history, available time and limits go in; the same builder produces the plan as for any
other method.

It does not replace the other methods. An athlete who wants Friel or Daniels keeps choosing
them; Synergy is the choice for "build it around me".

## 2. How it relates to what exists

- **Method article.** Like every method it is one KB article, `method-synergy` (topic
  `plan-methods`): a card for the builder (core principles, goal, advantages, disadvantages,
  for whom, sources) in Dutch with an English twin, and one fenced `toml` definition in the
  shape of `docs/plan-methods/README.md`. `query/plan_methods.py` reads it with the same
  completeness check; a missing table means the method is not offered and the builder says
  what is missing.
- **Rules are parameters.** Where another method writes a number (a 3:1 rhythm, an 80/20
  split, two hard days), the Synergy article writes a range with the rule that bounds it and
  a default inside it. A parameter set picks a value inside each range. The article does not
  copy rules from other methods; it cites the same evidence articles (`evidence-*`) and
  rule ids.
- **Builder unchanged.** `plan_builder` already resolves a method into phases, rhythm,
  taper, hard days, intensity split, weekly pattern and `[adjust]` and `[triggers.<id>]`
  rules. It receives the Synergy method resolved with the athlete's parameter set: the
  same structure as any method, with the athlete's values. No branch on `synergy` in code.
- **Season method and sport methods.** `season-method` still holds the shared season rules
  (races A/B/C, triggers). Synergy is a season method (`kind = ["season"]`) and works with
  the sport methods (Coggan for the bike, CSS for the swim) like the others; per sport it
  may leave a method open for the athlete to choose.
- **Not a blending layer.** Picking rules per athlete from several methods at run time would
  make the plan impossible to audit and the sources impossible to name. One article with
  bounded parameters keeps both.

## 3. Per-athlete parameter set

### 3.1 What it holds

A flat, small, typed set. Every key has a range, a default and a rule id in the article;
an unknown key or a value of the wrong type is refused by the check. A value outside its
range is kept and named, with the rule behind the range, never clamped silently: the range is
knowledge the coach weighs, not a block.

| Group | Keys (examples) | Range comes from |
|---|---|---|
| Load | `hours_min`, `hours_max`, `max_ramp`, `recovery_share`, `rhythm` | load and injury evidence |
| Intensity | `split` per phase (easy, moderate, hard share), `hard_days` | intensity distribution evidence |
| Recovery | `recovery_week_every`, `age_recovery_extra`, `taper_weeks` | masters, tapering, sleep evidence |
| Season | `phase_shares`, `race_block_sports` | season method |
| Add-ons | strength, mobility, core, tests, doubles: `off` / `allow` / `include` | the add-on tables |
| Limits | open limits (injury, medical, schedule) reference the athlete's limits, not copies | injury method |

The set also holds `basis`: per key, `default`, `data` (derived from the athlete's data),
`chat` (the athlete said so) or `coach` (the AI coach proposed it), with a short reason in
plain coach language. The basis is what the athlete sees behind a tap.

### 3.2 Where it is stored

With the plan settings, as one object `method_params` next to `method = "synergy"`. It is
not a new store and not a second plan model: the portal, the MCP server and the builder keep
going through `src/vibesynergy/query`. Reading merges in this order: article defaults, then
values from the data, then the athlete's and the coach's changes. The resolved set is what
the builder uses and what the audit tests.

### 3.3 Versioned in plan revisions

A change of the set is a plan revision like a change of any plan setting: the revision
stores the settings before and after (so the parameter diff is exact), its cause, the
changed weeks and its flags, and one undo restores the previous set and the weeks built from
it. A change that does not touch the planned weeks (a default that moves inside the
existing plan) still produces the revision, with no changed weeks. The set needs no schema
of its own beyond the settings object, so the first build needs no migration; a migration
is added only if a typed column proves necessary.

## 4. What the AI coach may change, and when

Two layers (AGENTS.md): the data layer is deterministic code (the builder, the checks, the
resolved set); the coaching layer is the AI coach choosing values with KB evidence. Code
never picks a coaching value on its own, it signals.

- **Who changes.** The athlete (settings, chat, a comment on a revision) or the AI coach
  through the existing plan settings tool and the replan run. Both write the same
  parameter set.
- **When the coach may propose.** At onboarding; on a replan trigger from the KB
  (`[triggers.<id>]` in the season method or in the Synergy article); on a signal the daily
  advice already has (a missed week, an injury, sustained low recovery, a test result, a
  new race, a changed schedule); and when the athlete asks.
- **How it shows.** A change by the coach or on request applies visibly: a revision with
  its reason, the diff of the parameters in plain words, undo and room for a comment. There
  is no approval queue and no extra "are you sure". The athlete's own edits that have
  consequences get a preview first, as for every setting.
- **Bounds.** The coach works inside the article's ranges and may leave one when the athlete
  or the context gives a reason: the change applies, and its revision says which range it
  leaves and why. The athlete may deviate from a default; the app says why only when a value is dangerous or
  extreme (for example a ramp far above `max_ramp`), and then offers a workable alternative.
- **Rate.** The replan's own debounce and daily limit apply; the coach changes the fewest
  parameters that answer the signal, and prefers the lightest action (`tune`, `rerender`,
  `replan`).

## 5. Onboarding in the AI chat

The chat is the entry point; the portal shows the result.

1. **Work out first.** From the data the system already has: sport mix and weekly hours of
   recent training, consistency, age band, recent load and its ramp, sleep and recovery
   baselines, races in the calendar, open limits and injuries. These become `data` values.
2. **Ask little.** Only what the data cannot say: the goal in the athlete's words
   (finish, a time, stay fit), the hours and days that are really free, anything that
   limits training that is not in the log. "None" is a valid answer; questions are asked
   positively ("which days work?"). Free text is allowed next to a few preset choices; a
   missing answer leaves the default.
3. **Show.** One short card: the plan's shape in plain coach language (hours, how hard,
   recovery rhythm, what is included), not a table of parameters. Behind a tap: each
   value with its basis and the evidence, and a list of options that do not fit, greyed
   with the reason.
4. **Confirm.** The athlete adjusts or accepts; accepting builds the plan, which is a
   revision with undo. Leaving the chat and coming back loses nothing: the draft set is kept
   with the plan drafts.
5. **Continue in the chat.** Later changes ("I have less time from March") go through the
   same path; the answer can be replied to.

## 6. Evidence and sources

- Every range and default in the article cites a rule id (`LOAD-*`, `INT-*`, `MAS-*`,
  `TIME-*`, `STR-*` and the existing ones) and every rule id resolves to an `evidence-*`
  article with a grade and a source listed in `docs/SOURCES.md` or the evidence article.
  A parameter without a rule id is not allowed in the article; the method check fails.
- Where evidence is weak or mixed, the article says so (grade) and keeps the range wide;
  the coach weighs it, the code does not enforce it.
- Safety is knowledge the coach weighs, not a hard block: code signals extremes and informs.
- Athlete-facing text follows the wording rules: the advice first, one short caveat, no
  provenance in the default view; provenance sits behind a tap, in logs and in MCP.

## 7. Works without AI

With no AI coach the athlete chooses `synergy` like any method and gets the article's
defaults, adjusted only by the deterministic `data` step in section 5.1 (for example hours
capped by recent training). The settings form shows the same parameters with their
defaults and ranges, and edits save with an explicit Save. Replan triggers that are plain
detectors (a fully missed week, an injury, a new race) still rebuild from the same set;
choices that need judgment wait for the coach and are not guessed by code.

## 8. Plan audit coverage

`plan_audit` builds seasons for a matrix of made-up athletes and checks invariants whose
thresholds come from the KB. Synergy joins the matrix like any method:

- the article's own sports, distances, hours, rhythms, taper and minimum season give the
  cases; the parameter set adds cases at both ends of every range and at its default;
- the invariants stay those of `plan_invariants` (hours, ramp, recovery week, taper,
  intensity split, hard days, add-on placement); no invariant is specific to Synergy;
- cases just outside a range must be named, never built silently; an unknown key or a wrong
  type must be refused;
- `tests/test_plan_audit.py` runs the fast set on the seed KB and the method check
  (`plan_methods.check`) covers the new article, including that every key has a rule id.

## 9. What shows where

- **By default** (plan builder, method choice): the Synergy card (a sentence of what it is,
  for whom) and, once set, the one-line summary of the athlete's set.
- **Behind a tap:** the parameters with basis and evidence, the revision history of the
  set, the options that do not fit and why.
- **Chat:** onboarding and later changes. **MCP:** read and write of the set, the evidence
  and the diff, for any AI coach.
- Checked at phone width (375 and 320), with an accessible name on every status icon.

## 10. Build steps, in order

Each step is one small pull request.

1. **Article and shape.** `docs/plan-methods/method-synergy.md` with the card (Dutch,
   English twin) and the definition with ranges, defaults and rule ids; extend
   `docs/plan-methods/README.md` with the `[params.<key>]` table shape. Seed it; the method
   check passes.
2. **Resolve.** `plan_methods` reads `[params]` and resolves a definition with a parameter
   set (deep merge, named errors for a broken set, a named signal for a value outside its
   range); the builder receives the resolved
   definition. Unit tests on synthetic data; builds with defaults only.
3. **Store and version.** `method_params` in the plan settings; revisions store before and
   after; undo restores it. MCP read and write of the set through the plan settings tool.
4. **Audit.** Add Synergy and its range-edge cases to the audit matrix; fast set in CI.
5. **Data step.** The deterministic derivation of `data` values from the athlete's data,
   with the basis recorded.
6. **Chat onboarding.** The coach protocol (`COACH_PROTOCOL.md`) gets the onboarding run:
   what to derive, what to ask, the card, confirm. Free text plus presets.
7. **Replan and coach changes.** Synergy's `[triggers.<id>]` and the coach's proposal path
   with visible revision, diff and undo.
8. **Portal.** Method choice, summary line, the tap-through with basis and evidence, greyed
   options with reasons; i18n Dutch and English; phone width and accessibility checks.
9. **Docs.** `docs/FEATURES.md`, `docs/MCP.md`, `docs/COACH_PROTOCOL.md` and the plan
   builder help article describe the behaviour as each step lands.

## 11. Decisions

- Synergy is a method article with parameters, not a layer over other methods (section 2).
- The set is stored with the plan settings and versioned through plan revisions (section 3).
- The coach changes it visibly, with undo and no approval queue (section 4).
- Without AI the article's defaults apply (section 7).
