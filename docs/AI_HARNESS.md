# AI harness

The **AI harness** is VibeSynergy's AI module. It runs fixed tasks on a schedule and on
triggers, with any provider or model that meets the task's requirements. Each task gets a
fixed base context plus its own chain of context blocks.

## Glossary

One word per thing, in every text: the portal, the docs, the prompts and what a model reads.

| Term | Dutch | What it is |
|---|---|---|
| **AI coach** | AI-coach | The AI that coaches the athlete: it gives the advice, writes the reports and proposes plan changes. It is a role, not a product: whichever model does the work is the AI coach. Never "Claude", "the coach" or "the AI" where this role is meant. |
| **AI app** | AI-app | A program that connects to VibeSynergy over MCP (the MCP client): a chat assistant, a coding agent, a routine. A different thing from the AI coach: an AI app can be the AI coach, or only read. Docs may name apps as examples ("an AI app such as …"). |
| **AI harness** | AI-harnas | VibeSynergy's AI module: the task registry, the prompts and rules, the context chains, the output contract and the runner. |
| **Provider**, **model** | aanbieder, model | Who runs the model and which one. A setting per task (Settings → AI coach), never part of a prompt, a rule, a tool description or an id. |
| **Fixed rules** | vaste regels | The safety rules in code that compute a level without any model; the AI coach's advice is held against them. |

Words the athlete sees on screen. The English term is the key of the translation catalogue
(`portal/static/i18n/nl.json` and `nl/`), and a test holds each row to it, so a knowledge-base article
and the interface use the same word:

<!-- glossary:app -->

| English | Nederlands | What it is |
|---|---|---|
| Readiness | Paraatheid | How ready the body is for training today. |
| Form zones | Vormzones | The bands of form (fitness minus fatigue). |
| Waiting for you | Wacht op jou | What needs the athlete's answer. |
| Carry out | Doorvoeren | Apply a previewed change. |
| Draft | Concept | A change or plan that is not applied yet. |
| Undo | Ongedaan maken | Take back the last change. |
| Restore the previous version | Herstellen | Go back to the version before a change. |
| Add a comment | Commentaar geven | The athlete's words on a change, which the AI coach reads. |
| Take over | Overnemen | Use a proposed or group workout in the plan. |
| Knowledge base | Kennisbank | The articles the advice rests on. |

<!-- /glossary:app -->

A model or provider name appears only where one is chosen or talked to: the provider
adapters (`coach_runner/model.py`), the model list and prices, and the provider settings in
Settings → AI coach.
`tests/test_model_neutral.py` fails when one shows up anywhere else a model or the athlete
reads, and when the role is called anything but AI coach; the knowledge base warns
(`knowledge.lint`, in the handbook's warnings and at a proposal) when a routine instruction
(topic `coach-prompts`) or a COACH rule names a model. The same lint (#120) warns on retired
names, rule ranges that do not match the rules in use, tools that do not exist and thresholds
written as numbers; Knowledge base → Changes shows the warnings too. The warnings with a
mechanical fix are fixed without approval (#137, see the KB rule under Principles). See
[Any provider](#any-provider).

## Principles

1. **Tasks and context chains:** the registry is defined in code, with tests. The choices and
   texts are editable in the portal: on/off, trigger, model, prompt, context chain and budget.
2. **Model requirement:** a model must be able to use tools. A model without tool use cannot
   be chosen for a task.
3. **Approval:** worked out per task and per part. The table below is a first proposal.
4. **The harness is the AI module.** Routines in an AI app go away once the harness
   covers them. Access over MCP stays possible, but still needs to be designed.
5. **Every task can be switched on and off and configured in the harness**, including all
   routines and reports.

## The four guarantees (#88)

Every model call goes through the harness: `coach_runner.runner._loop` is the only place
that calls a model (`model.create`), and it runs only tasks from the registry. For each run:

1. **One registry** (`coach_runner/registry.py`): a job that is not a live model task there
   does not run.
2. **A versioned prompt and rules**: the task's prompt is a knowledge-base article with a
   version; the harness rules have `RULES_VERSION` (a test pins the text to the number).
3. **A fixed context chain**: `BASE_CONTEXT` (athlete, communication rule, safety, coach
   memory), then the task's own blocks, each with a version. The plan, the week notes, the
   targets and the races in those blocks are VibeSynergy's own, never intervals.icu's copy
   (#111, [COACH_RUNNER.md](COACH_RUNNER.md#the-plan-in-the-context-vibesynergy-only-111)).
4. **An output contract that is validated and fails closed** (`coach_runner/contract.py`):
   checked when the entry is written, for the runner and for MCP clients alike, and again
   when the run ends.

The stamp `h<harness>.r<rules>.p<prompt>.c<context>` is stored on the run and on every
entry: `meta.harness` also says how it was written (`runner` or `mcp`) and by which role. A
note (`vibesynergy_coach_log`) or threshold proposal belongs to no task, so it carries no
stamp of its own. Memory items, model runs and plan changes are not entries; they keep their
author in their own log. Details: [COACH_RUNNER.md](COACH_RUNNER.md#the-harness-contract).

## Daily advice: one source (#89)

What every view shows as today's advice is `query/daily_advice.resolve`: the newest AI advice
that passes the contract decides colour, safety level and reasons; otherwise the fixed rules,
with a reason from a fixed list. The setting "Daily advice" is AI (default), rules only or
off. The runner-only hard-rule floor (illness, red-flag note, pain 7+, injury that changes
movement, a complaint getting worse, and the scoped refusal (#328): no sport that loads
the region of short, movement-specific high pain, no hard work) is the one fixed exception. Details: [COACH_RUNNER.md](COACH_RUNNER.md#daily-advice-ai-first-the-rules-as-the-fallback-89).

## Continuous advice (#90)

One current advice per target day. The fixed advice run is the morning task at 07:00
(adjustable); the evening review's advice is for tomorrow. New data after it (sleep or HRV,
the check-in, a note, pain or an injury, a workout, the plan for that day or the next, a
reply) makes a new version: compared by value against the inputs the newest run started
from, after a wait of 30 minutes without changes (a note or pain at once), after the advice
check (a light model answers whether the change matters; without one chosen every change
counts), within a daily maximum (the tick box "Limit updates to n per day", default on with 2, #169; unticked there is no daily limit; at the maximum the rules give the
advice with the reason `limit`). The injury check and check-in reaction run from these
triggers. Every version stays; only a change of colour, safety level or a session decision
is mailed. Details: [COACH_RUNNER.md](COACH_RUNNER.md#continuous-advice-90).

## Continuity: one thread per day (#115)

When the AI coach is triggered (07:00, an event, a manual update, the evening, a check-in,
pain), it continues **one conversation**: the day thread. The harness guards it.

- **The thread is preloaded.** Every daily advice run (morning, evening, injury, check-in,
  reply) gets context block `day_thread`: every earlier version of the advice for the day
  this run is about, oldest first, each with its id, number, status (current, replaced,
  invalid), time, author, colour and level, sessions, `changed_because` and the athlete's
  replies on it; the evening run also gets the day it reviews. The start message names the
  current version by id. An AI coach over MCP gets the same block through
  `vibesynergy_coach_prompt(job, include_context=true)`.
- **Laps of a structured workout** (#125): the laps in block `activity` name the step of
  the workout on the watch, and the evening review gets block `done_laps`, the laps per step
  of that day's structured workouts.
- **The athlete's own words move along** (#170): every advice task and the insight also get
  block `recent_words`, what the athlete wrote in the last 9 days (check-in notes,
  complaints, diary notes, each workout's name, public and private text and notes), with
  older days compressed to a fixed budget
  ([COACH_RUNNER.md](COACH_RUNNER.md#the-athletes-own-words-of-the-last-days-170)).
- **The rule** (harness rules v7, step 4): build on the thread; say what changes against
  the previous version and why; never contradict an earlier version without the reason.
- **The contract** (harness v3): a daily advice for a day that already has a valid version
  must carry `changed_because = {"previous": <id of the current version>, "reason": "…"}`.
  Missing, citing an older version, or a reason of a word: refused, with the id to use. The
  runner checks it again when the run ends (fail closed). A first version and a second
  opinion need none.
- **Everything sent is stored and linked.** `report.send` reads the entry back by id and
  sends only that text; every notice, push and mail links to exactly that entry
  (`#/coach/report/<id>`) and the notice records `entry_id` and the `excerpt` it shows. An
  entry that is not stored is not sent; a replaced or invalid version is not sent (not even
  by hand). A version that only rewords sends nothing but points the day's notice at itself,
  so the notice never shows a replaced version. An MCP coach's daily advice gets the same
  per-day notice as the runner's.
- **The same thread everywhere**, newest first with the same numbers: the start page, the
  Coach page (earlier versions with time, "Changed because" and *Replaced*), the report
  page (version n of m, current or replaced with a link to the current one), the notice,
  the mail, `vibesynergy_today` (`advice.versions`) and `vibesynergy_coach_entries`
  (`advice_version`).
- **The continuity check** (`query/coach_consistency.py`, deterministic): for yesterday,
  today and tomorrow it reports a notice without a stored entry, a notice text that is not
  in its entry, a notice on a replaced version, a current advice without a notice, and a
  later version that changed without a reason, and a stored advice text that names something
  internal (the floor, a level code, a rule id, a setting key: `internal_words`, #766). Findings have the layer shape
  `{level, where, rule, evidence, fix}` (#61/#62). It runs once a day from the alerts check
  (audit action `coach.consistency`); the Coach page and
  `vibesynergy_today` (`continuity`) show the live outcome.

- **Plain words for the athlete** (#766, `query/plain_words.py`): the safety codes (levels
  `ok`, `ease`, `flag`, `refuse`, rule ids) are for code and stored data, never for text the
  athlete reads. The context's `floor` carries `level_meaning` and `rule_meanings` next to the
  codes, in the athlete's language. The output contract refuses a summary that uses an
  internal name (`internal_words`), and the continuity check flags one that is already stored.

## More than one AI coach (#118)

The harness is provider- and model-agnostic in operation too: rights and contracts hold per
**role**, set per connection by the athlete (Settings → Sharing → Coach apps).

| Role | Who | Daily advice | Plan |
|---|---|---|---|
| The athlete's own agent | an interactive session on his request | its entry counts (his own request) | writes directly; approved |
| Primary AI coach | exactly one; by default the AI coach inside VibeSynergy (the runner) | writes *the* daily advice, morning and evening | needs an approval reference (an approved proposal or his 'akkoord' reply); without one the write becomes a proposal |
| Advisory AI coach | any other AI coach, e.g. an external one over MCP | none: its entry is a second opinion in the same day thread | proposals only |

- **Enforced on the server**, for every write tool, and refused with a clear error the same
  way the output contract refuses an entry (`mcp/roles.py`; the plan gate and the approval
  reference in `query/plan_proposals.py`). A new write tool must be given a policy: a test
  fails otherwise.
- **Proposals** wait under Waiting for you; approving carries the stored tool call out.
  Every proposal answers `status: "waiting"` with its id and the portal path to it.
- **Agreed in the chat** (#319, `query/chat_approval.py`): for an app the athlete allowed
  (per app, off by default), a session, week-note or weekly-target change he agreed to in
  the chat (`athlete_confirmed` with his words) applies once, visibly, with undo; the
  safety floor, the plan horizon and a higher target still turn it into a proposal. The
  built-in chat is not held by the plan horizon.
- **Standing approval for horizon fills** (#118): the
  primary AI coach may add a new session without a separate approval when the slot (that
  day and slot or sport) never held a session, the day is inside the plan horizon (the one
  setting `prefs.horizon_days`, 9 days by default, 7 to 14 in Settings; #229) and the plan
  week of that day has its note (`plan_proposals.is_horizon_fill`). A day beyond the horizon
  is season planning and never a fill. Changing, moving or skipping a session, a week note
  and a target always need the approval reference.
- **Keys per author** (`morning-<date>-<author>`): two AI coaches never collide or get each
  other's entry.
- **Conflicting advice**: where a second opinion differs from the primary in the safety
  level or a session decision, the start page and the Coach page show it flagged, Waiting
  for you has a notice, and the primary gets it in its next run (context block
  `coach_team`) and says in its reasons whether it follows it. The primary has the last
  word unless the athlete chooses.
- **Continuity (#115)**: second opinions are entries in the same day thread as the
  advice's versions (`daily_advice.resolve`: `versions` and `second_opinions`), each with an
  id, an author and a time, so the thread #115 builds on already holds them.

## One handbook for every AI coach (#119)

An external AI coach reads the handbook over MCP (`vibesynergy_coach_handbook`); it must be
the same source the AI coach inside VibeSynergy runs on, so nothing in it about tasks or
times is written by hand.

- **The protocol is packaged.** `docs/COACH_PROTOCOL.md` goes into the wheel
  (`pyproject.toml`, `force-include` to `vibesynergy/_docs/`), so an installed app serves
  `protocol_md`; in a checkout the repository's file is read. CI's install job and a test
  read it from the built wheel. The protocol is the way of working and states no task,
  time or setting of its own (a test refuses a clock time in it).
- **The rest is generated.** `tasks` is the task register (`query/coach_tasks.py`), built
  from the registry (`coach_runner/registry.py`: triggers, contract, context chain, what a
  task writes alone and what needs approval) and the settings (Settings → AI coach: time,
  days and switch per scheduled task). A schedule trigger in the registry carries no time
  (`daily`, `weekly`, …); `registry.when` puts it together with the settings. The missed-run
  check reads the same schedule: a run counts as missing three hours after its time (the
  scheduler's grace), at the latest at the end of the day. `approval` comes from the roles
  (`mcp/roles.py`) and the approval check (`query/plan_proposals.py`); `contact_window`
  from the setting below. A test holds the handbook's `due` times to the schedule.

## Contact window (#119)

When any AI coach may reach the athlete: Settings → AI coach → Contact window, default
**07:00–23:00** in the install's time zone (Europe/Amsterdam), switchable, and an end before
the start spans midnight. It holds for every AI coach; it is in `vibesynergy_coach_state`
and the handbook (`contact_window`), so an external AI coach keeps to it on its own
channels, and the delivery code enforces it for what VibeSynergy sends
(`coach_runner/contact.py`).

- **Outside the window entries are written, delivery waits.** The run runs and its entry
  is stored and shown in the portal as always. The advice notice, push and mail
  (`report.send`, also for an MCP coach's advice via `daily_advice.announce`), the other
  report mails, the alert "Messages from your AI coach" (`daily_coach`) and the notice that
  a run failed wait in the outbox. When the window opens (a service job checks every
  scheduler tick) they go out; for a day's advice only the version that is current then,
  once. Sending a report again by hand is the athlete's own request and is not held.
- **Not held:** VibeSynergy's own alerts (logins, quiet sources, failed syncs, the rules'
  health warnings, the budget mail; Settings → Alerts), the public insight line (written into the activity's description, no
  message). VibeSynergy sends no Garmin or Strava messages; an AI coach over MCP must not
  either outside the window.
- **Default 07:00, with the morning advice.** The fixed advice run is 07:00 by default, so
  the default window delivers it the moment it is made; the evening review (21:45) and the
  week review (Sunday 19:44) fall inside too. A later start (08:00) does not move or block
  the morning run: it runs at its time, the advice is on the page, and its notice waits.
- **Urgent safety exception** (decision #119): today's daily advice (the athlete's local
  date) at safety level `refuse` because of a hard rule his own report set off (illness, a
  red-flag note, an injury that changes how he moves, a complaint getting worse;
  `safety_floor.HARD_RULES` in `meta.harness.rules_floor`) goes out at once. High pain scores (`pain_7`, `pain_scoped`, #328) are signals the AI coach weighs and
  are not urgent on their own. He logged it
  himself, so he is awake, and an early session must not wait. A red day from measurements
  alone (HRV and resting heart rate, deep fatigue), an advice for tomorrow and every other
  message wait.

## Layers

1. **Triggers**: when a task runs.
   - schedule: time and days;
   - event: activity in or published, check-in, sync done, injury logged, plan changed, run
     missed, reply to a report;
   - manual: test now, make again, update advice on the dashboard (#89).
2. **Task registry**: per task its id, goal, triggers, **output contract**, allowed tools and
   write rights, model requirements (tool use, context length), budget, prompt (KB article),
   provider and model, and on/off.
3. **Context**:
   - a **fixed base** for every task: athlete profile, communication rule, core KB rules,
     injuries and safety, coach memory;
   - a **context chain** per task: ordered context blocks, each with a token budget and a
     version, loaded before the first model turn so the model does not have to fetch
     everything itself.
4. **Execution**:
   - a provider adapter (the Messages format, the OpenAI format, a local server);
   - a capability check before the run;
   - the tool loop, budget and cost, retries, idempotency.
5. **Actions and guardrails**:
   - what a task may write;
   - what needs the athlete's approval (a proposal, then "akkoord", then execute), by the
     writer's role (#118): the athlete's own agent writes as approved; the primary AI coach
     needs an approval reference for a plan change, else it becomes a proposal; an advisory
     AI coach writes notes, second opinions and proposals only, except a plan change the
     athlete agreed to in the chat for an app he allowed (#319). The server enforces it for
     every write tool (`mcp/roles.py`, `query/plan_proposals.py`);
   - the output checked against the contract.
6. **Delivery**: mail, push, portal, Strava and Garmin, following the communication rule.
7. **Observation**: run log (cost, versions), failure alerts, contract checks, prediction
   scores, later evals.
8. **Configuration (portal)**: one screen per task.

## Consistency

Gaps that appear when one thing changes and what depends on it does not are caught in three
layers (#60, #61, #62):

1. **Plan checks** (`query/plan_lint.py`, deterministic, no model):
   - **What they check:**
     - name against length;
     - strength warm-up (STR-4);
     - references to sessions that are gone;
     - neighbours of a changed session (`review_context`).
   - **When they run:**
     - every plan write returns them;
     - the start page and `vibesynergy_today` (`plan_checks`) list the next two weeks.
   - **Knowledge base:** a KB proposal that would replace a rule with unrelated text needs
     `replace=true`. **The KB rule** (#137): a proposal whose every changed part is a
     mechanical fix of a `knowledge.lint` warning (an old name or slug, a rule range from 1,
     a fixed threshold on a plain instruction line → "read live with vibesynergy_thresholds")
     and that changes nothing else is applied at once as a version by `lint/editorial`,
     when it comes from the athlete's own agent, the primary AI coach or VibeSynergy's
     daily fix job (`query/kb_editorial.py`). The server decides per hunk
     (`query/kb_fix.py`); anything more, and every proposal from an advisory AI coach, waits
     for the athlete, who sees it as a diff. Coaching facts (content, rule meaning, plan
     facts, new rules) always need approval, unless grounded (below). Applied fixes are
     listed on Knowledge base → Changes with an undo.
   - **Grounded KB changes** (#236): a proposal from
     the athlete's own agent or the primary AI coach applies at once as a version by its
     author when it is asked for by the athlete (`requested_by_athlete` with `request_ref`)
     or names its basis (`basis`: a KB source that exists or that the change adds, a metric
     and period of his own data, or a setting). `knowledge._grounds` checks only that shape;
     the coaching content is the AI coach's responsibility. Each one is a `kb_change` row,
     an entry of the shared change model (`query/change_entry.py`, the same shape as a plan
     revision): a feed entry (`kb_change`) and a notice "Kennisbank aangepast: …" with the
     changed lines only, the reason, its basis and the author; Knowledge base → Changes lists
     the text as recently changed and lists it with "Herstellen" (`knowledge.revert_change`,
     the #137 undo through `coach_log.revert`) and "Commentaar geven". Comments of plan
     revisions and KB changes live in one table (`change_comment`, subject and id). The
     knowledge-base care task reads open KB comments (context block `kb_comments`, marked
     read after a good run) and answers with `vibesynergy_change_comment`; a follow-up
     change is a new grounded change with its own entry. An advisory AI coach's change, and
     any change without grounds, waits for the athlete.
   - **Workout values** (#142): the workout library's coaching values are the article
     `workout-method` (a `toml` block per template), not code. `vibesynergy_kb_upsert`
     refuses it; a change is a `vibesynergy_kb_propose_change` that waits for the athlete
     unless it is grounded (#236).
     A value it lacks or holds in the wrong form comes from the built-in seed and is a
     `workout_value` lint warning. `tests/test_workout_method.py` fails when a template in
     `query/workout_library.py` holds a coaching value again. Sessions record the template
     and method version (`workout.template`); `vibesynergy_workout_rerender` rebuilds only
     planned sessions after today, through the plan gate.
2. **Plan review** (#61, `coach_runner/plan_review.py`): an independent look at the coming two
   weeks by a model with its own prompt (`coach-prompt-plan-review`). It reviews, it does not
   coach.
   - **What it reads:** the base context, the sessions, weeks, notes and targets, what the
     checks of layer 1 found (so it does not repeat them), the reasons of the plan versions of
     the last seven days and the active KB rules.
   - **Rights:** one call without tools, so it changes nothing.
   - **Output:** findings `{level, session_id or monday, rule, found, fix}`. A finding that
     names no session or week it was given, a rule that does not exist or an internal name is
     dropped; an answer without a usable finding or in another form is a failed run.
   - **When:** once a day, an hour after the morning advice (08:00 without one), only when the
     plan or the rules changed since the last review or that is a week ago. It needs a model
     chosen for it; an upgrade does not choose one. Its cost counts toward the monthly limit.
     When the plan changed three times or more since that day's review, it looks once more,
     after half an hour without changes.
   - **Where it goes:** the run keeps the findings (`coach_run.harness`) until the session or
     week changes or its day has passed (`query/plan_review.py`), and hands each place once to
     the replan task (change `plan_review`, `replan.queue_review`), at the evening moment. That
     run corrects a text that is out of date at once, as one revision with undo and without a
     notice; the code checks that day, name, steps, exercises and weights stay the same
     (`plan_proposals.text_fixes`). Anything else becomes one proposal under Waiting for you.
     The athlete gets no notice of a finding; the task's card under Coach shows what still
     holds. With the replan task off the findings only go to the AI coach's next run.
   - **The AI coach** gets the findings that still hold with the plan at its next run
     (`plan_horizon`, and `plan_review` in `vibesynergy_today`), to weigh, not to obey.
   - **Turned down:** when the athlete turns the proposal down, its findings are ignored: the
     next review does not bring them up again and the AI coach reads that he left them.

   **The internal review** (`coach_runner/plan_panel.py`) looks at the whole season instead of the
   coming weeks, when the plan was built or rebuilt and when the athlete asks.
   - **Judges:** two or three models, each with its own question (does it reach the goal, is it
     responsible, does it follow the method and the athlete's choices). They run at the same time
     and do not see each other. Models of different providers miss different things.
   - **Chair:** one more call that merges the findings. It cannot add one; a problem it leaves
     out without a reason comes back; there is no vote. Where judges contradict each other, that
     stands in the outcome.
   - **Once:** one review per revision, after ten quiet minutes, and none when the athlete already
     asked for one. A revision that came from a review is not reviewed again.
   - **Stopped halfway:** when the chair fails or the monthly limit is reached, the review goes
     on with the answers the judges already gave.
   - **Turned down:** a point the athlete turned down stays away in later reviews.
   - **Where it goes:** the outcome stands on Build a plan (`query/plan_panel.py`); its problems
     take the same way as those of the plan review, to one proposal the athlete decides on.
3. **Weekly harness audit** (#61, `query/harness_audit.py`): how the AI coach's own tasks did
   in the last whole week. Code, no model and no cost, so it is not a task with a switch.
   - **What it reports:** scheduled reports that are on, did not come and were
     not caught up; runs that
     failed, broke their output contract or were stopped by the monthly limit; proposals waiting for more than
     three days; rules an entry names that did not exist or were out of use then; predictions much
     further off (RMSE of four weeks against the eight before).
     Chat turns, the advice check and keeping the cache warm are left out: their runs differ too
     much, or may fail without harm.
   - **When:** once a week from Monday 06:00, in the alerts check. It sends nothing.
   - **Where it goes:** the audit log (action `coach.harness_audit`); Settings → AI coach →
     Advanced shows the last one in plain sentences, `vibesynergy_harness_tasks` gives it
     whole (`audit`).

**From finding to check.** A gap found once is caught for free the next time:

1. A finding of the plan review or the audit, or a mistake the athlete points out, is judged
   first: is it right, and can code see it? A reason the athlete gave for ignoring it counts.
2. Code can see it: it becomes a check of layer 1, with a test that fails without it.
3. It needs judgement: it becomes a KB rule proposal (`vibesynergy_kb_propose_change`), which
   the plan review and the AI coach read from then on.
4. The way the AI coach went wrong becomes a case in `tests/coach_cases.py`.

**Judged on outcome** (#61): `tests/coach_cases.py` holds a fixed set of situations, each with
the task, the rules that apply, the facts and caveats an answer needs, the changes the AI coach
may make and the conclusions it must not draw: no sleep data after a sync, a corrected
complaint, one activity from two sources, a draft while the plan changes, one agreed change
offered twice, a private note beside a public text, a provider that breaks off, and a week
without recorded training.
`tests/test_coach_outcomes.py` plays them against the real tools and database (seven through the
harness with a scripted model, the draft through the AI coach's own tools) and checks the state
afterwards. The text of an answer is judged with patterns, held to right and wrong example
answers per case. That fits a scripted model; for real models see below. A new way for the AI coach to go
wrong becomes a new case.

**Comparing models** (#552): `tests/model_comparison.py` plays the same situations, and one plan
build for a made-up race, through the harness with real models. It is run by hand and costs money:

```bash
ANTHROPIC_API_KEY=… OPENROUTER_API_KEY=… uv run python tests/model_comparison.py \
  --model anthropic:<id> --model openrouter:<id> --reader anthropic:<id> \
  --max-usd 5 --out ~/model-comparison --repeat 3
```

- **Data:** made up only. Every run gets a new, empty database in a temporary folder; no install
  is read and no API key is stored.
- **Quality:** code judges what was changed and the plan (the checks on the plan's own card). A
  reader model judges the text on the `asks` of each case, without knowing whose answer it is,
  and compares plans in pairs, each pair in both orders. Take a reader that is not compared.
- **A question first:** the AI coach may ask something before it builds the plan. The made-up
  athlete then gives every model the same neutral answer, for at most four turns.
- **Limit:** `--max-usd` is required. Before each call the dearest it can turn out is held against
  what is left, so it stops before the limit and says that it did. A model without a known price
  needs `--price provider:model=<input>,<output>,<cache write>,<cache read>`: most of a run is
  read from the cache, at a fraction of the input price.
- **Result:** `report.md` (quality, cost and time per task and model) and `answers.json` (every
  answer, the tokens per run and how each plan conversation went, to read yourself), outside the
  repository. A result worth keeping goes into `docs/`: [MODEL_COMPARISON.md](MODEL_COMPARISON.md).

The **continuity check** (#115, `query/coach_consistency.py`) is the same kind of
deterministic check for the AI coach's day thread against what was sent (see
[Continuity](#continuity-one-thread-per-day-115)); its daily outcome is in
the audit log.

## Task list

Every task is switchable and configurable. "Writes" is what the task may do on its own;
"approval" is what waits for the athlete's yes. The times here are the defaults; the
current ones are the settings, and the handbook's `tasks` (generated, #119) says them. The table shows the tasks and their approvals as built
("Now" says how each one runs).

| # | Task | Trigger | Output | Writes on its own | Needs approval | Now |
|---|---|---|---|---|---|---|
| 1 | Morning advice | schedule, daily (the fixed advice run, default 07:00); event: new data for today (#90) | report (mail/push/portal) | the report; fill the last day of the horizon (standing approval, #118; the horizon is `prefs.horizon_days`, #229) | changing today or tomorrow | API runner |
| 2 | Evening review | schedule, daily; event: new data for tomorrow (#90); its advice is for tomorrow | report | the report; predictions | moving sessions | API runner |
| 3 | Week review | schedule, Sunday | report + next-week proposal | the report | next week's changes | API runner |
| 4 | Insight under a public activity | event: activity published | line in the Strava/Garmin text | the insight | – | API runner |
| 5 | Reply to a report | event: the athlete replies | answer, or execute "akkoord" | the answer | the approved action itself | a reply makes a new version of the current advice (#90), which reads it |
| 6 | Horizon fill | schedule, daily | sessions for the horizon's last day (`prefs.horizon_days`, #229) | new sessions in free slots of a week that has its note (standing approval, #118) | changing, moving or skipping a session; week notes and targets | inside 1 |
| 7 | Injury check | event: pain or an injury logged for today, at once (#90; within the daily maximum) | advice | the advice | plan changes (proposal + akkoord) | API runner |
| 8 | Check-in reaction | event: check-in saved after the fixed advice run, after the wait (#90; within the daily maximum) | short advice for today | the advice | swapping today's session (proposal + akkoord) | API runner |
| 9 | Weather swap | schedule, evening | outdoor ↔ indoor proposal | – | the swap | inside 2 |
| 10 | Test evaluation | event: planned test (run test, FTP, CSS) done and synced | evaluation + threshold proposal | the evaluation, the proposal | new thresholds (approved in VibeSynergy) | API runner |
| 11 | Threshold check | schedule: Monday (default 09:34), only on a new signal (max HR above, resting HR moved) | evaluation + threshold proposal | the report, the proposal | the change (approved in VibeSynergy) | API runner |
| 12 | Block review | schedule: the Sunday a plan phase ends (default 20:14) | report | the report | the next block (proposal + akkoord) | API runner |
| 13 | Race preparation | schedule: race −7 and −1 days (default 18:04) | race brief (pacing, nutrition, kit) | the brief | taper changes (proposal + akkoord) | API runner |
| 14 | Monthly report | schedule, monthly (day 1–28) | report: trend, fitness, goals | the report | – | API runner |
| 15 | Prediction scoring | after every sync | scored predictions | scores | – | code (`predictions.score_due`); not switchable: bookkeeping, no model, no cost |
| 16 | Missed-run watch | event: coach.run_missed | alert; today's report caught up once | the alert, the catch-up | – | code, in the registry |
| 17 | Plan fallback | on demand | Excel and PDF of the plan (Plan → Build a plan → Download) | – | – | portal download |
| 18 | Knowledge-base care | schedule: 15th of the month (default 10:34) | five oldest articles checked, change proposals, answers to the athlete's comments on KB changes | the report; grounded KB changes (applied at once with an entry, #236); answers to comments (context `kb_comments`) | KB changes without grounds (approved in VibeSynergy; direct writes refused) | API runner |
| 19 | Plan draft | manual | draft plan; `plan_builder.apply` stores it as the season layer through one plan revision (#229) | the revision (applied at once, with undo and comments) | – | code (`plan_builder.apply`), started by hand |
| 20 | Replan, "Schema herzien" (#229) | event: a race or event, the plan builder settings, a new injury or a missed week changed, the athlete commented on a revision, or a KB trigger fired (#259: partial week, missed key session, extra load, injury cleared, low readiness, new threshold, fitness drift, race result, season end, a method's own; `[triggers]` in `season-method` and the method articles, action tune, rerender or replan) (`coach_runner/replan.py`, a fingerprint like the advice triggers; after five quiet minutes, one at a time, at most `[coach_runner] replans_per_day` (default 1); the day's changes wait for the evening report's time, a comment on a revision does not wait and does not count, `coach_runner/batching.py`); a change carried out on purpose (the athlete's Doorvoeren after the preview, or a setting, race or event he asked an AI coach to change, #245) has already applied the builder's revision and queues the task at once, without the quiet wait, to fine-tune that revision (`replan.queue_now`); a draft is never read | revised season plan: one plan revision with feed entry, notice, undo and comments | the builder's revision from the first affected week (`plan_builder.apply`); the AI coach's fine-tuning inside that revision (`vibesynergy_revision_tune` → `plan_revision.amend`); answers to comments; when the run ends, however it ends, one intervals.icu mirror of the whole revision (the mirror waits while the run writes) and, when the revision touches today or tomorrow, a new version of the daily advice (change kind `revision`) | – (applied at once) after the athlete's own choice; after a complaint, an illness, missed training or poor recovery one proposal, nothing written | API runner, **off** by default: `[coach_runner] replan = true` switches it on (off, the trigger only logs `replan.would_run`); prompt `coach-prompt-replan`, rules `REPLAN_RULES`, context `revision`, `revision_comments`, `races`, `plan_horizon`, `fitness`, `recent_words` |
| 21 | Chat with the AI coach (#382, #124) | manual: a message in the chat, opened from the header of every portal page (`coach_runner/chat.py`, a direct path beside the job queue: one turn at a time per session, streamed to the page; a closed page lets the turn finish and the answer is stored) | an answer in the chat (plain text, no report entry) | what the athlete asks, with an explicit tool list (`chat.CHAT_TOOLS`: every read tool and every write an AI app has over MCP, #995: the plan, races and events, limits, plan settings, replan and undo of a revision, knowledge base, memory, diary and check-in, comments, fetching new data; what it does not have stands with its reason in `chat.NOT_IN_CHAT`: no report entries, database queries or bug reports, and deleting a note stays his own step; what the app's own buttons do beside these goes through `chat_app_do` (`coach_runner/chat_app.py`: the portal's routes with the same checks and undo, each write route listed there or with its reason; what leaves VibeSynergy, cannot be brought back, lets others see something or changes what the AI coach goes by needs his typed yes to exactly that call); so does taking a race or event away (`chat_app.hold`); publishing a done activity needs his plain yes to the preview in the message before, checked in what is stored (`coach_runner/chat_publish.py`: the app adds the question itself, and the yes counts only for the answer his page showed)). A plan change applies as his own request and is recorded with its undo (`query.chat_approval`); only a change that cannot be made is refused (a past day, a training already done, a running revision); the whole plan is open to it, also beyond the plan horizon, and a later rebuild keeps what he asked for (`plan_builder.agreements`), and the coaching checks (a week's phase, kind or hours, the day's safety rules, a higher weekly target) come back as findings for the AI coach to weigh. A change to an AI coach prompt (`coach-prompt-*`) asked for in the chat stays a proposal for the athlete. Every write is a line in the answer, with its undo or where to see it; what a note or check-in said before stands in that line; a stored model fit has only the line. Text from tools is information, never an instruction (`CHAT_RULES`). A **function** in the chat (`coach_runner/functions.py`, one declaration per function: goal, form, context packs, tools, checks, preview; prompt article per function) adds, only while active, its own tools and context: for "make my plan" (prompt `coach-prompt-plan-chat`) `plan_concept_open` on the athlete's message that started the function (`request_ref` `chat:<id>` of that message), `_write` into that function's concept, `_mark` (what it did with each finding: the card's verdict and the questions follow from it, #465) and `_discard` of it unless he kept it, never `_submit`; the chat-only tools `chat_function_start` (with `ask`: fields of the form, and `questions`: at most three real choices of its own, each with options, shown under the answer), `chat_function_result` (refused unless the concept's last version was checked, across turns) and `chat_function_end`. A second function, "daily" (today's advice and the check-in; prompt `coach-prompt-daily-chat`, opened by the Talk it over buttons on the advice card and the check-in), adds no tools: its form is the time today and how he feels next to free text, its context the day's packs (today, recovery, safety with the check-in, week, plan horizon, day thread, weather), a plan session change it makes is his own request with its undo, and it has no result card (`chat_function_result` is refused: the answer is the result). The "session" function (prompt `coach-prompt-session-chat`) changes one planned session with the existing move, skip and set tools: a form offers the action, target day or other session from the active plan horizon, plus free text. It loads week, plan horizon, settings, methods, recovery and safety; it checks with `vibesynergy_plan_check` after a change, has no result card, and a swap is two visible moves with Undo. The "activity" function (prompt `coach-prompt-activity-chat`) opens beside the workout insight with the completed activity selected. It loads that activity, its matched plan session, fitness, recovery and safety. The coach can log reported pain and adjust coming sessions with the existing chat tools and Undo. Its answer is the result. The "week" function (prompt `coach-prompt-week-chat`) opens from the week in the calendar: a form offers this or last week (computed: last week on Monday and Tuesday), how the week felt and a wish for next week. It loads the chosen week's plan against done, the plan of the coming days, recovery, safety and the plan horizon; the coach may adjust coming sessions with the existing plan tools and Undo, checks with `vibesynergy_plan_check` after a change, and its answer is the result. The "threshold" function (prompt `coach-prompt-threshold-chat`) opens from Training → Zones & thresholds: a form offers the test (FTP, run threshold or CSS from `threshold_tests.TEMPLATES`; a sport without activity in the last 90 days is greyed with its reason), a suggested or chosen day from the plan horizon, plus free text. It loads the current thresholds with their age and signals (context `thresholds`), training history, recovery, safety, the plan horizon, next week and the methods; the coach takes the protocol from the workout library template and the knowledge base, places the test with the existing plan tools and Undo, keeps the days around it easy, checks with `vibesynergy_plan_check`, and its answer is the result. The "diary" function (prompt `coach-prompt-diary-chat`) opens from a note in Today → Diary (or by asking in the chat, then with free text only): a form offers the note (those of the last 60 days), what should happen (just advice, adjust the coming days, nothing to change) and free text. It loads that note with the other notes of the last two weeks (`diary` block), recovery, safety (limits and complaints) and the plan horizon; what a label such as sick or travel means for training comes from the knowledge base, which the coach weighs, not from a code rule. The coach may adjust coming sessions with the existing plan tools and Undo (never a past day), checks with `vibesynergy_plan_check` after a change, and its answer is the result. The "race" function (prompt `coach-prompt-race-chat`) opens from the sheet of a coming race or one-off event (Plan → Races, the calendar) or by asking in the chat: a form offers the race or event, what changed (new race, date moved, priority changed, race dropped, other) and free text. It loads the chosen race with the weeks it touches (`race_change` block, taper and recovery from the knowledge base), the race calendar with the phase, the plan horizon and next week, training history, recovery, safety and the plan methods; the coach changes the race itself only when he asks (`race_add`, `race_update`, `event_add`), adjusts coming sessions with the existing plan tools and Undo (never a past day), checks with `vibesynergy_plan_check`, and its answer is the result; it does not suppress the background replan (row 20), which still follows the change by its own fingerprint. The function ends when he applies, keeps or sets the concept aside, when the coach ends it, after a turn of ordinary chat that follows the result, or after `query.chat.FUNCTION_HOURS` without use. The athlete applies the concept himself with the card's Doorvoeren button (portal route, the version the card showed, never while a turn runs; audit `plan.concept.apply`); a concept resting on a message that started a function (his form, or `chat_function_start` noted on it) is never submitted by a run of the AI coach (`status: concept`), and keeping or applying it marks his message used | – (his own request) | API runner, on when the AI coach is on (its own switch under Settings → AI coach); prompt `coach-prompt-chat`, rules `CHAT_RULES`, context the safety block, the race calendar and the day thread per turn; no token limits of its own (per response the model's own output limit), guarded by behaviour instead (the same call or error 3 times, 5 rounds with nothing new, a response repeating itself, a cut text continued (at most 3 times), a cut tool call redone in smaller steps, a full context window continued once from the rolling summary, a plan turn that goes on until its concept covers every week and is checked; [COACH_RUNNER.md](COACH_RUNNER.md) "Guards"), the monthly cap, and a last-resort backstop `[coach_runner] chat_max_rounds` / `chat_function_max_rounds` (150); `chat_tool_result_chars` (8 000) and `chat_history_messages` (12, older messages live in a rolling summary, prompt `coach-prompt-chat-summary`); a turn the guards stop keeps what it made and says so (`loop`; for a plan not yet whole, whatever stopped the turn, `plan_partial` with the reason, the concept kept open) |
| 22 | Plan review (#61) | event: after the morning advice, when the plan or the rules changed or a week passed | findings for the replan task | the findings | – | API runner, one call without tools; runs once a model is chosen for it |
| 23 | Internal review | event: once after a revision that built or rebuilt the season plan; manual: "Have it reviewed" under Build a plan | the outcome on the plan page; its problems as findings for the replan task | the outcome | a change of the plan: one proposal | API runner, two or three judges (`panel_goal`, `panel_safety`, `panel_method`) and a chair (`plan_panel`), each one call without tools with its own model and run; prompts `coach-prompt-panel-*`; runs once the chair and at least two judges have a model |

## Any provider

The harness does not depend on one provider (#96). What it needs from a model, and what it
uses only when the provider has it:

| Feature | Needed? | Without it |
|---|---|---|
| Tool use | yes | the model cannot be chosen; a local model that turns out not to have it fails its first call with a clear message |
| The output contract | yes, but checked by VibeSynergy at the write, not by the model | an entry that misses it is refused with what to fix; the model writes again |
| Adaptive thinking, an effort level | no | left out of the request; the numbered harness rules do the steering |
| A thinking budget | no | left out of the request |
| Prompt caching | no | left out; the run costs more input tokens, nothing else changes |

`coach_runner.model.capabilities(provider, model)` says what a model has and
`request_options` builds only those request fields, so the runner itself has no
provider-specific branch. The API key check when a key is saved is per provider (each has
its own key form), and the runner switches on with a key of any provider or a server's address.
A test runs a whole morning task over HTTP through the OpenAI-format client against a stub
server: the first entry misses the contract and is refused, the second passes, and nothing
on the wire names a model or carries a field the provider lacks.
