# API coach runner

The AI coach can run inside VibeSynergy on your own API key, with the provider and model
you choose ([AI_HARNESS.md](AI_HARNESS.md#any-provider)), instead of as routines in an AI
app. It does the jobs the routines did, and more (see the task list in
[AI_HARNESS.md](AI_HARNESS.md#task-list)), with the same
prompts and the same VibeSynergy tools, and adds a mailed report with a reply box in the
portal. It is **off by default**; nothing calls the API until it is switched on in
Settings → AI coach with an API key.

Code: `src/vibesynergy/coach_runner/` (runner, schedule, tools, prompts, settings, pricing,
report), `query/coach_runner.py` and `query/coach_replies.py` for the portal,
`portal/coach_runner_api.py`. Migration `0038` adds `coach_run` and `coach_reply`.

## How a run works

| Job | When (Europe/Amsterdam) | Prompt | Writes | Report mail |
| --- | --- | --- | --- | --- |
| `morning` | daily 07:00 (the fixed advice run, #90), and on new data for today | `docs/coach-prompts/morning.md` | entry `morning`, key `morning-<date>` | "Advies voor vandaag – zo 1 nov"; a later version "Advies voor vandaag bijgewerkt – zo 1 nov", only on a real change (#147) |
| `evening` | daily 21:45, and on new data for tomorrow; its advice is for tomorrow | `evening.md` | entry `evening`, key `evening-<date>` | "Advies voor morgen – ma 2 nov": named after the day the advice is for (#138) |
| `injury`, `checkin` | on pain or an injury (at once), on the check-in (after the wait) | `injury.md`, `checkin.md` | entry `note`, key `<task>-<date>-event-…` | "Advies voor vandaag bijgewerkt – …", only on a real change |
| `weekly` | Sunday 19:44 | `weekly.md` | entry `note`, key `weekly-<date>`, summary starts "Weekreview <ISO-week>" | "Coach weekreview – …" |
| `insight` | on `activity.published`, the day's workouts together at the evening report's time | `insight.md` | `activity_assessment` with `public_insight` | none |

1. **Trigger.** The scheduler asks `coach_runner.schedule.due` every tick; a due job is
   queued as a `coach_run` job (dedupe key `coach_run:<job>:<date>`). A job still starts up
   to 3 hours late (after a restart, say), never on the next day. The insight run is queued
   by an *internal subscriber* of the agent events (`schedule.on_agent_event`, see
   [EVENTS.md](EVENTS.md)) in the same transaction that stores the `activity.published`
   event, only for activities still missing their public insight. No HTTP is involved.
   When it starts follows `tasks.insight.timing` (Settings → AI coach → Tasks, the Insight
   card; `coach_runner.batching`): `direct` (the default) queues the run at `activity.ready`
   (that event already waits for the quiet minutes in which a second source copy merges, and
   the run names the workout by the group id it has when it runs), `next_run` and `fixed`
   wait for `activity.published`, then for the next scheduled report of the day (or a
   triggered run, which releases the waiting insights) or for `tasks.insight.time` (none: the
   evening report's time). Waiting workouts join one queued run (`payload.bundle`, at most
   `context.MAX_ACTIVITIES` workouts; then a second one), so the fixed context is paid once a
   day; with nothing left to wait for today the run goes at once. An activity gets one first
   insight run whichever event comes first (`insight_busy`, `public_insight_missing`). The
   workout page says when it comes (state `evening`). A redo, a rewrite and the Publish tick
   go at once as before. `[coach_runner] insight_batch = false` writes every insight at once,
   whatever the setting says. The monthly limit and the task's handler apply as for any run.
2. **Lane.** `coach_run` jobs run in their own worker lane (`coach`), so a run of a few
   minutes never holds up syncs or Strava webhooks.
3. **Prompt.** System = the MCP guide (`GUIDE` in `mcp/server.py`) + the task prompt (the
   knowledge-base article `coach-prompt-<job>`, else `docs/coach-prompts/<job>.md`) with its
   leading HTML comment stripped and routine-only instructions rewritten (SendUserMessage →
   the entry's summary; ToolSearch and the Garmin connector → the VibeSynergy tools and
   intervals.icu), then **the harness rules** (`coach_runner/prompts.py`, versioned; see
   [The harness contract](#the-harness-contract)). Edit the article to change what the AI coach does; the
   next run uses it. `[coach_runner] prompts_dir` points elsewhere if wanted. The first user
   message holds the date, ISO week, the idempotency key to use, **the athlete's unread
   replies** (or, for an insight, the fire payload `event=… event_id=… activity_ids=…`) and
   **the preloaded context**: the fixed base (safety and the race calendar; the athlete,
   the communication rule and the coach memory are in the cached prefix, see "Prompt caching"
   below) and the task's own chain.
4. **Tools.** The same MCP server as `/mcp`, called in-process
   (`MCPServer.call_tool`), so every call goes through `vibesynergy.query`, checks its scope and
   is audit-logged with client `coach-runner` (author `client:coach-runner`, label
   "AI coach (API)"). Scopes are those of an AI app that coaches: `read`, `coach.write`
   (entries, knowledge base, public insight) and `plan.write` (VibeSynergy's plan), plus a
   task's own (`plan.propose` for the test, threshold and KB tasks). Each task is shown only
   the tools its family needs (`coach_runner/task_tools.py`, the AI cost proposal): `coach`
   (morning, evening, injury, check-in, reply, catch-up), `report` (weekly, monthly, block,
   race), `measure` (test, thresholds), `replan` and `kb`; what their prompts and the harness
   rules name, on a common core of read tools and the coach's own writes. Tasks of one family
   share the cached prefix (#260); a tool outside the list is refused when called, like an
   unknown one. The tool schemas the model gets are slimmed (`tools.slim_schema`): without
   the generated titles and the null form of optional parameters, about a fifth of the
   definitions; an AI app over MCP gets them whole. Knowledge-base articles are never
   preloaded: the task finds and reads one with `vibesynergy_kb_search` and
   `vibesynergy_kb_get` (the harness rules say so). Never
   offered: `sql`, `publish`, `sync` (`vibesynergy_refresh`), `diary.write`.
   The insight run only gets the activity, plan and knowledge tools and `vibesynergy_coach_write`
   (no diary, health or earlier entries), may only write `activity_assessment` for the
   event's activities, and a `public_insight` naming health, diary or injury details is
   refused back to the model (INS-2). The check is code (`query/public_health.py`), the same
   for every model and for AI apps over MCP; the chat's name and public text go through it too.
   A line it would refuse that is already on Strava or Garmin stays there, and goes nowhere else.
5. **Model loop.** One request per turn with tool use, through the adapter of the task's
   provider (the Messages format or the OpenAI format; `coach_runner/model.py`), with the
   provider, model and thinking level the task has in Settings → AI coach (see "A model per
   task" below). No model is named in code: a new
   install chooses its models first, and until then a task skips with one plain line (see
   "No model chosen" below). Where the provider has
   them: the task's reasoning level (below) and prompt caching; elsewhere they are left out
   and the run is the same otherwise. Prompt caching: see
   "Prompt caching" below. No refusal fallback to another model: a refused run fails.
6. **Report.** After the loop the runner finds the entry by its idempotency key and checks
   it against the task's contract once more. Its text is mailed through `alerts.deliver`
   (the `[mail]` settings and the alert address of Settings → Alerts), with a link to
   `#/coach/report/<id>` in the portal. Unread replies that were in the start message are
   marked read with the run id. No entry, or an entry outside the contract, means the run
   failed: nothing is mailed and the athlete gets the failure message.

## The harness contract

Every AI call goes through the harness (#88), with fixed rules, a fixed prompt and a fixed
output contract, so the coach works the same way every time and
with every model.

### Every model call

There is one place in the code that calls a model: `runner._loop` (`model.create`). Nothing
else imports a model client. `runner.run` is reached from the scheduler (`schedule.handle`),
from events (`schedule.on_agent_event`), and from Test now / Make again in the portal and
`vibesynergy_harness_run` over MCP, which all queue the same `coach_run` job. A redo of one
activity's insight (`vibesynergy coach redo insight <activity_id>`, or
`vibesynergy_harness_run(task="insight", activity_id=...)`, #158) queues it too, with run key
`redo-<activity>-<time>` and entry key `insight-<activity>-<run key>`.

| Call | Registry | Versioned prompt + rules | Fixed context chain | Contract, fail closed |
| --- | --- | --- | --- | --- |
| `morning`, `evening` | yes | yes | yes | yes, with `safety` and the target day |
| `injury`, `checkin` | yes | yes | yes | yes, with `safety` and the target day |
| `weekly`, `monthly`, `block`, `race` | yes | yes | yes | yes |
| `test`, `thresholds`, `kb` | yes | yes | yes | yes; proposals also by their own tools |
| `insight` | yes | yes | yes (no health in it) | at the write: INS-2 guard and the public-line rules; no entry is allowed |
| `reply` | one call without tools: a short answer in the thread of the report (`coach_runner/reply_answer.py`); the reply also makes a new version of the current advice (#90) | yes (base, day thread, replies, plan horizon, recent words) | – | – |
| `plan_review` | one call without tools: an independent look at the coming two weeks of the plan (`coach_runner/plan_review.py`, #61); its findings go to the replan task | yes (base; then the coming two weeks, the checks' findings, recent change reasons, rules) | – | the form of the answer; a finding without a known session, week or rule is dropped; one about a week goes once a session enters or leaves it or its target changes |
| `plan_panel` | the internal review of a new or rebuilt season plan (`coach_runner/plan_panel.py`): `panel_goal`, `panel_safety` and `panel_method` each make one call without tools, then the chair makes one that merges them | yes (base; then the whole season, the races, the settings, the checks' findings, the method, rules); the chair gets the findings only | – | the form of the answer; a finding without a known session, week or rule is dropped, and so is a point of the chair that rests on no finding |
| `catch_up` | code, no model | – | – | – |
| advice run (#89, #90) | the `morning` task at 07:00 and, for new data, `morning`, `injury`, `checkin` or `evening` | yes | yes | yes, with `safety` and the target day |
| Daily review narrative (`query/daily_coach.py`) | no model: `narrative_enabled` is false and the text is fixed | – | – | – |

Guarantees:

1. `runner.run` refuses any job that is not a live model task, before a model client
   exists, so nothing runs without a context chain and a contract.
2. The contract is enforced, not only reported: see below.
3. The rules have a version, `RULES_VERSION`, pinned to the text by a test, and every run
   and entry carries its stamp.
4. An MCP coach gets the same harness: the same rules, context and contract come from one
   source.

### Rules any model can follow

The harness rules are written for every model that can use tools, not only the strongest:

- **numbered steps** in a fixed order (read the context, decide the safety level, weigh,
  write, repair a refused write, what to do when it cannot be decided);
- **decision rules** instead of prose: the four levels and their colour, start from the
  rules' level, stricter is always allowed, milder only with the reason, never milder for
  illness or real pain;
- **the data preloaded** in the context, so nothing depends on the model choosing the right
  tools first;
- **the output as a schema with a worked example**, and the mistakes that are refused;
- only what applies: the safety steps are in the rules of the daily advice tasks only, and
  each task's own word limit is filled in.

Room for judgement is named, not left open. Step 3 lists what the rules cannot weigh and the
model must: the check-in against the measurements, measurement gaps, what was already done
today and how, and complaints or pain without an injury log. The model has to say in
`reasons` what tipped it, and in `override_reason` why it went milder than the rules; only
repeating the rule outcome is not accepted as a reason by the rules, and an empty `reasons`
is refused by the contract.

### The output contract

`coach_runner/contract.py`, called by `vibesynergy_coach_write` before anything is stored,
for the runner and for an MCP client alike. A write that misses it is **refused** with a
message that names every problem, so one more try can fix them all; the model repairs it
within the same run. Nothing invalid is stored, mailed or shown.

| Check | Rule |
| --- | --- |
| Target day | `for_date` is today for `morning`, `injury`, `checkin`; today or tomorrow for `evening`. In a run, "today" is the run's day. |
| Length | the summary is within the task's word limit × 1.5 (70 for the daily advice, 100 for test and kb, 150 for the reviews). |
| Safety (daily advice) | `safety = {level, colour, reasons, override_reason?}`: a known level, the colour of that level, 1-5 reasons. |
| Against the rules | a level milder than the rules' floor needs `override_reason`. The runner can never soften the red flags `sick`, `red_flag_note`, `affects_movement` or `pain_worsening`. Pain scores (`pain_7`, `pain_scoped`, #328) are signals it weighs: it may go milder with `override_reason`, and keeps a session in `floor.restricted_sessions` only with a `note` saying why it spares the region. |
| Task | `task` must be a registry task and write that task's entry type. |

**Validity, not approval.** The contract checks form and validity: the schema, a consistent
safety outcome, the target day, and the idempotency key that keeps a retry from writing
twice. Approval follows from the writer's **role** (#118, docs/MCP.md "Roles per
connection"), enforced by the server:

- **The runner** is the **primary AI coach** (client `coach-runner`) and acts on its own
  (scheduled and event tasks). Its daily entry is the daily advice. A plan write needs an
  approval reference (`approval_id`: `reply:<id>`, the athlete's 'akkoord' reply, whose id
  is in the start message, or `proposal:<id>`, a proposal he approved, listed in the
  context block `coach_team`); without one the write is stored as a proposal under Waiting
  for you. One standing approval: a new session in a slot that held none, in a plan week
  that has its note (filling the horizon), is written directly. It can never soften illness or real pain.
- **The athlete's own agent** over MCP acts on his request: its writes are approved.
- **An advisory AI coach** over MCP gives a second opinion: its daily entries are shown
  beside the advice, its plan changes are proposals (unless the athlete agreed to one in the
  chat and allowed that app to apply it, #319), and where it differs from the
  primary in safety level or a session decision the runner gets it in `coach_team` and
  says in its reasons whether it follows it. The primary has the last word unless the
  athlete chooses.

When the athlete gives the primary role to another connection, the runner becomes an
advisory AI coach and its entries second opinions.

`meta.harness.via` (`runner` or `mcp`) and the author (`client:coach-runner` or the app's
own client id) say which path wrote an entry.

After the loop the runner checks what only the run knows (`runner.contract_issues`): the
entry is of the task's type, for the run's day, within the length, written under this run's
harness, with its safety outcome. Any issue fails the run: the entry is marked
`meta.harness.valid = false`, it is not mailed, the run is `failed` with
`output contract: …`, and the athlete gets the failure message.

Every entry stores `meta.safety` (the validated outcome: level, colour, reasons, override)
and `meta.harness`: `version`, `via` (runner or mcp), `task`, `stamp`
(`h<harness>.r<rules>.p<prompt>.c<context>`), `current`, `follows_current` and `rules_floor`
(the rules' level and rules at that moment). #89 can read the AI's colour and safety level
from `meta.safety`, treat an entry without it or with `valid = false` as "no valid advice",
and show where the AI and the rules differed from `rules_floor`.

### Safety in the context

The base block `safety` (version 4) is in every task's context and carries:

- `floor`: the rules' level, colour, the rules that fired, each one's reason, and notes;
- `sleep_check` (#100): the night's automatic sleep check with the athlete's choice on top:
  `state` (`ok`, `suspect`, `incomplete`, `bad`), `auto_state`, `override` (`incomplete`,
  `ok` or null), `metrics` (per metric its own state), `not_counted_metrics` and `reasons`
  (sentences), or null when there is nothing to say. Since #100 it replaces
  `sleep_incomplete`; a night updated later is one of its reasons;
- `readiness_parts` (#125), only after a night that takes some of them out: the morning
  readiness `score` with `score_counts`, and `parts` (`sleep`, `sleep_history`, `hrv`,
  `recovery_time`, `acute_load`, `stress_history`), each with Garmin's `pct` and `counts`;
- `measurement`: whether the night was updated after its first reading and which readiness
  reading counts;
- `checkin`, `complaints`, `pain_today`; in a run with block `recent_words` (#170) the
  check-in's note is only there, in full, and `checkin.note` points to it;
- `injuries`: the injury log of the last 14 days; a complaint whose latest pain entry has a
  pattern (#328) also carries `body_part`, `side`, `latest_date` and `pattern` (only the
  fields that were filled in: what is not there is unknown, not 0);
- per sport (#328), only when a complaint restricts a sport: `floor.sports` (per sport
  family the level, stricter than the day), `floor.restricted_sessions` (today's sessions in
  those sports: never `keep`), `floor.restrictions` (per complaint what triggered what, which
  sports rest and why, what stays fine and what must be true to resume) and
  `skips_to_reconsider` (sessions an AI coach skipped on an older reading whose sport the
  latest reading no longer rests: reconsider, never put back without approval).

Each part is built on its own: an empty injury log does not hide a floor that fired, and a
part that fails says so and leaves the rest. The insight task writes a public line, so its
safety block is the injury log only.

### The activity in the context (#158)

The `activity` block (version 4; the `insight` and `test` tasks) is a compact view per
activity, a brick's holder and parts up to five (`context.activity_view`): first
`own_words`, per source the title and the description without VibeSynergy's own block
(`publication_format.find_blocks`, then `journal.personal_text`) and the linked notes (text
only, a note that repeats a description is given once); then `summary` (sport, date,
duration, distance, pace or speed, heart rate, power, ascent, load), `effort` (RPE and Feel
with their labels), `intensity` (the same numbers as ready facts: minutes per heart-rate
zone and from zone 4 up, the average and peak heart rate against the threshold heart rate
of that day, Garmin's label and training effect; each part only when its data is there),
compact `laps` (index, duration, distance, heart rate, power, pace or
speed, intensity) and `zones` (seconds per HR and power zone). No provider `extra`, no
account, profile or owner fields. The block fits itself to its 8000 characters
(`fit_activities`) and is never cut afterwards: the laps give way first (a `laps_total`
stays), then the zones, the effort and the summary; the athlete's own words never.

### The athlete's own words of the last days (#170)

The AI coach works as in one uninterrupted session with a moving context. Block
`recent_words` (in the chains of `morning`, `evening`, `weekly`, `injury`, `checkin`,
`reply` and `insight`; `coach_runner/recent_words.py`, data from `query/recent_words.py`)
holds what the athlete wrote in the last `[coach_runner] recent_words_days` days (default
9, at most 31), newest day first, one entry per day, also a day without words:

- `checkin_note`: the full check-in note;
- `complaints`: each pain entry logged that day, with the complaint's title, pain, timing
  and the athlete's note;
- `notes`: diary notes that are not about a workout (an AI's notes are left out; a note
  over several days once, on its first day in the window);
- `workouts`: per workout its id, sport and the newest version of its own `name`, `public`
  and `private` text (`workout_texts.texts`), plus linked `notes` not already in those
  texts. `private_is` says private texts and notes are context only.

The block fits itself to its 9000 characters and is never cut afterwards. Today and
yesterday stay verbatim. Older days are compressed oldest first, in steps (each text to 240,
120, then 60 characters, cut at a word with " …", then left out with a count in
`left_out`) until the block fits; a complaint is never shortened and no day is left out. A
compressed day has `samengevat: true`; `vibesynergy_notes`, `vibesynergy_injuries` and
`vibesynergy_activity_texts` give the full text. The compression is deterministic, so the
same words give the same block and nothing is cached. Only when today's and yesterday's
words alone are over the budget does the block go over it.

No text is given twice in a run: a paragraph repeated between a workout's texts and its
notes is given once (`workout_texts.unseen`), today's check-in note is only here, and the
insight's own workout is in block `activity` (here `"see": "activity"`). The insight writes
a public line (INS-2), so it gets only the names and public texts of the other workouts of
those days: no check-in notes, complaints, diary notes, private texts or workout notes.

### The plan in the context: VibeSynergy only (#111)

Every context block that carries the plan reads VibeSynergy's own plan model and race list,
never intervals.icu:

- `plan_horizon`, `plan_next_week` and `plan_match`: the sessions and week notes of
  `plan_model.view`; `plan_horizon.guard` is the Garmin check of those sessions only.
  `plan_match` (version 2) also has, per session, what was done (#116): `match` (done,
  changed, missed), `planned` and `done` as one line each ("Zwemmen duur 40' — 3x300
  Middel", "lap_swimming 2500 m, 68' — 5x50 + 3x100 · RPE 3"), `check` (`match`,
  `differs`, `not_checked`) and the `deviation`; `today` (version 2) has the same per
  session. A `structure` deviation means another workout than planned, from the laps;
- `today` and `week`: `vibesynergy_today` and `vibesynergy_week`, built on
  `vibesynergy_plan`, whose planned sessions, week notes, targets and races are
  VibeSynergy's own. A Garmin workout or event that is not VibeSynergy's (Garmin Coach's
  "Basis", "Drempel", one added by hand in Garmin) is not in any block, nor in
  `plan_horizon.guard` (`plan_horizon` and `week` version 2, #153). So the advice never
  mentions it;
- `races` (version 2): VibeSynergy's race list with its A/B/C priority; the primary race
  is the next A race (#120).

intervals.icu only holds a copy that it passes on to other services. No tool of
the AI coach reads or writes that copy (#207). A test (`tests/test_plan_source_vs_only.py`) changes an
intervals.icu event and checks that the advice, the AI coach's context and the dashboard stay
the same.

### The same harness over MCP

An AI coach that works over MCP (a routine in an AI app, another agent) is held to the same
harness:

1. **Same text.** `vibesynergy_coach_prompt(job)` returns the task's prompt and `rules_md`,
   the harness rules from the same constants the runner uses, with a short note on how an
   MCP coach reaches VibeSynergy instead of the runner's.
2. **Same context.** `include_context=true` returns the runner's preloaded chain for that
   task and day.
3. **Same contract**, enforced on the server at `vibesynergy_coach_write`.
4. **The version on the entry.** The client passes `harness=<stamp>`; the entry records it
   and whether it is the current one. A write under an old or missing stamp is stored with a
   warning, so the Coach page and `vibesynergy_coach_entries` show which entries followed
   the current harness.

`vibesynergy_coach_threshold_propose`, `vibesynergy_coach_memory_write`,
`vibesynergy_model_run_write` and the plan writes carry no harness stamp: they validate
their own input and refuse what is invalid, and each call is audit-logged with its client.

### The fallback rules

The fixed rules (`query/safety_floor.py`, `query/dashboard.py`) are what the page shows when
there is no valid AI advice ([Daily advice](#daily-advice-ai-first-the-rules-as-the-fallback-89)):

- **Deviation from the plan** (`plan.deviation`) looks at intensity and RPE, not at
  duration alone. *Harder*: heart-rate time above the planned zone ceiling (10 minutes and
  15% of the session, or more); the ceiling is the highest "Z<n>" in the session's name,
  zone 1 for a training you give, zone 2 for a session planned easy. *Longer*: over 25%
  longer and not at a low effort (RPE above 4, or without an RPE, heart rate not nearly all
  in zones 1-2). Longer at a low effort is the session as planned. *Shorter*: over 25%
  shorter, named as such. *Structure* (#116): the planned steps against the laps
  (`query/plan_match.py`): another main set (3x300 planned, 4x50 + 3x100 swum) or a tempo
  block in a steady session; a few bad swim laps do not count, and laps too thin to judge
  give "done, not checked" (`comparison.check` `not_checked`). The advice says which it was.
- **No vendor score needed** (#322): a watch's readiness score decides (`low_readiness`) only
  when the night has no HRV, sleep or resting heart rate of its own; otherwise it is the note
  `readiness_supports`. Without night measurements the check-in is the picture: a poor answer
  gives `checkin_low` (ease). With neither, the headline is "Recovery unknown", the plan stays
  and the check-in is asked for.
- **The sleep check** (#100, `query/sleep_quality.py`; tests: `tests/test_sleep_check.py`):
  every night is checked against fixed rules (heart rate during the sleep window, the window
  against the usual bedtime and wake time, the stages, HRV over the night, a night updated
  later, the check-in) and marked `ok`, `suspect`, `incomplete` or `bad`, per metric. A
  metric that is `bad` or `incomplete` does not count for `short_sleep`, `low_readiness`,
  `low_hrv` or `rhr_up`, and the floor adds a note that says so; a `suspect` one still counts,
  with a note. The athlete's "yes, incomplete" or "no, it's right" (Today, or
  `vibesynergy_sleep_check_set`) beats the check. The harness rules (version 8, step 3b): a
  metric of a bad or incomplete night is weighed less, the advice leans on the check-in,
  resting HR and the trend, and says in one sentence that the night is uncertain. A changed
  mark is a new signal (trigger kind `sleep_check`, with the wait).
- **Measurement gaps** (`query/measurement.py`, from the raw history VibeSynergy keeps): a
  night that grew by an hour or more after its first reading is reported; a readiness from
  before the night was complete does not count; when the day's readiness is a later
  recomputation (after training), the floor judges the reading after waking up. The advice
  says so when the two readings fall on different sides of the rule.
- **Advice branches**: an amber day with a session still to come says what amber means
  for it; a session that could not be matched does not lead the advice on a red day.

Tests: `tests/test_harness_safety.py`.

## Daily advice: AI first, the rules as the fallback (#89)

One function decides the advice for a day: `query/daily_advice.resolve` (or `current`,
which computes the rules first). The dashboard (`advice`), the Coach page (`GET
/api/advice`), `vibesynergy_today` (`verdict` and `advice`), the red-day alert and the
report mail all read it, so they give the same text, colour and level
(`tests/test_daily_advice.py`).

**The setting** "Daily advice" (Settings → System; `daily_advice` in `/api/prefs`):

| Value | What decides |
| --- | --- |
| `ai` (default) | The newest **valid** AI advice for the day: colour, safety level, reasons and text. Without one, the rules, with the reason shown. |
| `rules` | The fixed rules only. The dashboard leaves the coach's messages out of the advice card. |
| `off` | No daily advice; the card says so and links to the setting. |

**Valid** means: a coach entry for that day (`morning`, `evening`, or a `note` from the
`injury` or `checkin` task) whose `meta.safety` passes `contract.check_safety` again on
read, and that the runner did not mark `meta.harness.valid = false`. An AI output that
misses the contract never counts.

**One fixed exception** to "everything from the AI": the autonomous runner can never
soften the hard rules (illness, a red-flag note, pain 7/10 or more, an injury that changes
how you move and a complaint getting worse; `safety_floor.HARD_RULES`). Pain scores and
the scoped refusal of #328 are signals it weighs). That is checked where the runner writes; a write
over MCP is the athlete's own request and is exempt. It is not a setting; the setting's help
text says so.

**The fallback reasons** (`daily_advice.REASONS`, a fixed list, each shown on the page):

| Reason | When |
| --- | --- |
| `no_run` | No valid advice and no run for the day yet (or one still queued or running). |
| `run_failed` | The newest advice run **for that target day** failed, before any valid advice for the day or after it (a refresh, a pain or check-in reaction). A run only counts for its own target day: the evening run prepares tomorrow, so its failure never touches today's advice. |
| `contract` | The AI output is outside the contract (colour, safety or reasons missing, or marked invalid). |
| `ai_off` | The setting is AI but the coach runner is off and no AI app wrote valid advice. |
| `unavailable` | The monthly budget is used up, or the provider could not be reached or refused the key. |
| `new_signal` | A hard rule fired after the AI wrote (it was not in `meta.harness.rules_floor`), and the new run failed or could not run. |
| `limit` | New data came in after the AI's advice and the daily maximum of updates is reached (#90). |

**A hard new signal** (sickness, a red-flag note, pain 7+, an injury that changes movement)
after the advice queues one new `morning` run at once (`schedule.enqueue_advice`, run key
`signal-<day>-<rules>`, at most once per day and set of signals). The check runs where the
advice is read (the dashboard, the alert check every few minutes), so it does not depend on
which page logged the signal. While that run is queued or running the AI advice stays,
marked "updating"; the rules take over only when it fails, cannot run (runner off, budget,
another day), or ends without a valid advice that saw the signal.

**Updating**: new data that will make a new version (#90) shows "your AI coach updates this
advice in a few minutes"; a run in progress for the day shows "updating"; an AI advice whose
inputs changed with no update coming (`needs_revision`, or updates switched off) shows "New
data came in since this advice was written". None of these is a fallback.

**Shadow**: the rules keep computing (`verdict` and `safety` on the dashboard stay the
rules' own outcome, which the contract checks a coach against). Where the AI's colour or
level differs from the rules', the page shows it under "Why this advice" and it is logged once per
day, entry and rules outcome: `audit_log` action `advice.shadow`, `outcome` `lenient`
(the AI is milder), `stricter` or `other`, with both outcomes in `detail`.

**Manual refresh** ("Update advice" on the dashboard; `POST /api/advice/refresh`, then
`GET /api/advice/refresh?key=…&jobs=…` for progress): queues a sync of every enabled source
for today, then one advice run (`morning`, run key `refresh-<time>`, trigger `manual`) that
waits for those syncs (deferred without using an attempt, at most 10 minutes). Without AI
(setting, runner off, budget) only the syncs run. A run that fails gives the fallback with
its reason.

## Replan trigger and task (#229)

On the same scheduler tick as the advice triggers, `coach_runner/replan.py` compares the
season plan's inputs with a stored fingerprint: every race and event that is not over (date,
end date, priority, distance, sport, kind, deleted), the stored plan builder settings, the
injuries (kind `injury`) that started, whether last week had planned sessions and no
activity (a missed week), and the athlete's comments on a plan revision that no replan run
read yet. A new injury, missed week or comment counts; one that ends or rolls out of view
does not, and neither does a race that is over. Every change is kept in the runner's state
doc `replan_trigger` (`fingerprint`, `checked_at`, `last`, `pending`) and the audit log.

**Switch: `[coach_runner] replan` in config.toml, `false` by default.** Off, the trigger only
logs (`audit_log` `replan.would_run`, `queued: false`). To switch it on:

```toml
[coach_runner]
replan = true          # queue the replan task (default false)
replans_per_day = 1    # at most this many a local day (default 1; 0 stops them)
replan_batch = true    # wait for the evening report's time (default true)
```

On, a change is added to `pending` (`replan.pending`) and the task **replan** ("Schema
herzien", task 20 in [AI_HARNESS.md](AI_HARNESS.md)) is queued once nothing changed for five
minutes (at most 30 minutes after the first change), so several race edits give one replan
(`replan.queued`, run key `replan-<hash>`). Since the AI cost proposal the day's changes wait
for the time of the evening report and go in one run (`coach_runner.batching`); a comment
(`replan.URGENT_KINDS`) and a change the athlete carried out on purpose do not wait and are not held back by `replans_per_day`, though they are in the day's count. The week
note that a moved, skipped or changed
session leaves behind is bundled too (#942): the change itself is immediate, and the new text
follows after 20 quiet minutes (at most 25 after the first change) for the week of today or
tomorrow, so the next advice reads it, and with the day's run for a later week. After a rebuild
the notes are rewritten at once. Never two at once: while one is queued or running,
new changes wait for the next. A run that only rewrites notes after small changes is a small run
(`replan.notes_only`, #1002): it is shown the few tools of the family `replan_notes` and reads
the weeks and the writing style, not the whole method. After a rebuild, an undone
revision, a concept or one change that leaves more than two notes behind, or with anything else
to do, it is a full run. Both are told beforehand how a note's totals add up to the week's hours,
so a note is written once. Like every run nothing is queued with the runner off, over its
monthly cap, or with the task switched off in Settings → AI coach; the notice of a revision the
AI coach made waits for the contact window.

The run: `replan.prepare` takes the pending changes, works out the cause ("Race added:
Hometown 10K (B)", in the athlete's language) and the first affected week (a settings change
or a race that anchors the season, an A race or the last race: next Monday; a B or C race or
an event: its week, minus the KB's easy days before it), and runs `plan_builder.apply` from
there when the builder's inputs changed: one revision with that cause, merged with past days,
agreements and hand edits. Then the AI coach (prompt `coach-prompt-replan`, rules
`REPLAN_RULES`, context blocks `revision` and `revision_comments`) fine-tunes with
`vibesynergy_revision_tune` inside that same revision, and answers comments; every other
write tool is refused in this run. A comment has no builder revision: the AI coach's
first change makes one with the run's cause. When the builder
changed nothing and no comment waits, the run ends without a model call (`no_change`). After
a good run the comments it was shown are marked read. Tests:
`tests/test_replan_foundations.py`, `tests/test_replan_task.py`,
`tests/test_replan_notes_only.py`.

**What the app only observed is proposed, never applied.** `replan.split` keeps the athlete's
own choices (races, settings, limits, comments, a threshold taken over) apart from what is
only weighed: a new injury or illness, a missed week and every other trigger. The weighed
part gets a run of its own (`replan.proposes`): no builder, no rerender, and
`vibesynergy_revision_tune` stores its call as one proposal
(`plan_proposals.propose_adjustment`; a newer one replaces an open one) with the versions of
the weeks it touches. Approving carries it out as one revision with the run's cause, or is
refused when one of those weeks changed since. `missed_key` and `extra_load`
(`replan.SMALL_TRIGGERS`) start no run.

### KB triggers (#259)

The fingerprint also holds `signals` (`coach_runner/replan_triggers.py`): per trigger the
keys of its current occurrences. Which triggers exist, their thresholds and their action
come only from the KB: `[triggers.<id>]` in `season-method`, deep-merged with the chosen
training method's `[triggers]` (which may also add its own, with `kind` naming the
detector, or switch one off with `on = false`); a sport method's triggers act on its sport
only and take over the season's trigger of the same id there. Detectors: `partial_week`,
`missed_key`, `extra_load`, `injury_cleared`, `low_readiness`, `new_threshold`,
`fitness_drift`, `race_result`, `season_end`, `intensity_drift`, `test_trend` (`lactate` has
no data yet). The shape is in [plan-methods/README.md](plan-methods/README.md#replan-triggers-259).

A new key of a trigger that was there before is a change (`triggers.fired`, `<id>:<key>`);
a trigger seen for the first time only sets its baseline, so a new KB rule never floods.
Streaks (low readiness, fitness drift, grey zone) keep the key they started with, so they
fire once. The pending changes carry `trigger_info` (the trigger, its action, its rule's
article and its data); `replan.pending` / `replan.would_run` hold it in `detail.triggers`,
and the revision's cause has one item per trigger (`kind` `trigger`, a clear cause). A
trigger with a key missing or not valid, or whose data VibeSynergy lacks, stays off; the
list is in the state doc (`triggers_off`) and in the audit log (`replan.triggers_off`)
whenever it changes. The heavier detectors run at most every 15 minutes (`HEAVY_EVERY`).

The action is the heaviest that the fired triggers name, each the lightest that works for
itself: `tune` sends the run to the AI coach without a builder revision; `rerender` builds
the planned sessions after today again from their templates (`workout_rerender`), skipping
hand edits and agreements, as one revision (no changes and nothing to tune: no model call);
`replan` runs the builder from next Monday, like a settings change. The run's first message
names each trigger with its data and, after an A race, asks the AI coach to prompt for the
next season. Tests: `tests/test_replan_triggers.py`.

## Continuous advice (#90)

The advice is revised all the time, and every view shows the newest state. Code: `coach_runner/triggers.py`; tests:
`tests/test_continuous_advice.py`.

**The fixed advice run is the morning task, moved to 07:00** (Settings → AI coach → Tasks →
Morning advice, time and days adjustable): one run, one cost and one mail at the start of
the day, and a check-in or sleep that comes in later makes a new version. A schedule saved
with `schedule_version` 1 gets the 07:00 morning time once; its other choices stay, and a
time chosen after that holds.

**One current advice per target day.** The morning advice and every update during the day
are for today; the evening review's advice is for tomorrow (`daily_advice.target_day`,
`meta.harness.target` on the entry). The evening entry keeps `for_date` = the day it
reviews (as `daily_coach.target_date` reads it); a runner's evening write for
another day is refused in the run, so the model repairs it. So last night's evening advice is
today's AI advice until the 07:00 run. Advice for a past day is archive. Every version stays
in the log; `daily_advice.resolve` gives the newest valid one, `versions` (newest first,
each with `changes`, `trigger` and what really changed against the version before), and
`entry.changes` / `entry.differences` for the current one. The dashboard says when the
advice was written and why ("Updated 10:32, after your check-in. Changed: colour amber →
green."); the Coach page lists the earlier versions under the advice card.

**One view per advice (#147).** Every place reads an advice through
`query/advice_view.view(entry)`: `label` ("Advies voor vandaag – za 21 nov"), `stamp`
("Bijgewerkt 13:48, na je training", or "Geschreven 21:46, avondvooruitblik" for a first
version), `why` (from `meta.harness.changes` and `trigger`: na je training, na je
check-in, nacht binnen, plan gewijzigd, na je notitie, na je pijnmelding, na je reactie,
op je verzoek, ochtendupdate, avondvooruitblik), `state`, `verdict`, `recovery`, `notice`
and `push`. The banner, the push, the mail, Meldingen, the start page, the Coach feed, the
report page and the MCP (`advice.view`, `advice_tomorrow.view`, `advice_view` in
`vibesynergy_coach_entries`) show those words; none builds its own. A portal notice stores
only which entry it is about; `alerts.for_portal` makes its text from that entry when it is
read, so old notices show the current wording. The colour follows the day: `state` is
`colour` ("Oranje – Doe het wat rustiger aan") until the day's planned sessions are done
and the version says so (it marks each done, skipped or missed and none is still to keep,
adjust or propose); then `done` ("Gedaan voor vandaag", with "Herstel: oranje – <the first
stored reason>"). The colour, its reasons and the decisions come from the stored entry; the
plan (`query.plan`) only says what was planned and what was done.

**When a version is sent (#147).** `advice_view.notable`: the first version of a day, or
another colour, a stricter safety level, or a session whose decision changes to keep,
adjust, skip or proposal (held against the newest earlier version that names it). A
session that is now done or missed, a milder level in the same colour, or wording is
quiet: no push and no mail; the day's notice points at the new version and keeps its
`version`, so a notice the athlete closed stays closed. The contact window and its urgent
exception (#119) are unchanged.

**The day thread (#115).** The versions are one conversation. Each item in `versions` has
`version` (1 is the oldest valid one), `of`, `status` (`current`, `replaced` with
`replaced_by`, or `invalid`) and `changed_because`. Every daily advice run gets them in
context block `day_thread` (oldest first, with the athlete's replies; the evening run also
the day it reviews), and the start message names the current version: "De huidige versie
voor die dag is advies #1018 … geef changed_because = {"previous": 1018, …}". The output
contract refuses a later version without `changed_because` citing that id
(`contract.check_changed_because`), and `contract_issues` fails a run whose entry ignores
the thread. "Changed because: …" is under "Why this advice"; the Coach page marks earlier
versions *Replaced*, with their time and why, linked to their own report; the report page
is called "Advies", with the label, the stamp and "Eerdere versies (n)", and a replaced
version says "Replaced by a newer version" with a link to the current one
(`GET /api/coach/report/<id>` → `view`, `versions`, `thread`).

**What is sent is what is stored (#115).** `report.send` reads the entry back by id and
sends only that stored text, linked to `#/coach/report/<id>` (mail, push and notice; the
push opens that page). A daily advice version that is not the current one for its day is
never sent, also not by Send again. A version that only rewords is not sent, but the day's
notice is pointed at it (`quiet`). The continuity check (`query/coach_consistency.py`, once
a day from the alerts check, live on the Coach page and in `vibesynergy_today`) reports any
gap: a notice without its entry or with a text not in it, a notice on a replaced version, a
current advice without a notice, a later version without its reason, and (#147) a label
that contradicts the day (`label_day_state`: a colour to act on while every session of the
day is done and no new version is on its way, or "done" while a session is still open).

**Triggers.** Every daily-advice run stores a fingerprint of its inputs at its start
(`coach_run.harness.inputs`: one short hash per kind). On every scheduler tick
`triggers.due` compares the inputs now with the newest run for the target day:

| Kind | What is compared | Waits |
| --- | --- | --- |
| `sleep` | `sleep.*` daily values and the sleep sessions of the target day | yes |
| `hrv` | `hrv.*` daily values of the target day | yes |
| `sleep_check` | the night's sleep check (#100): its state, what does not count, the athlete's choice | yes |
| `checkin` | the target day's check-in | yes |
| `note` | notes covering the target day or the day before (illness is a note tagged sick) | no |
| `injury` | open injuries, and pain logged for the target day or the day before | no |
| `activity` | workouts of the target day and the day before (sport, duration, distance, purpose, load) | yes |
| `plan` | planned sessions on the target day and the day after | yes |
| `revision` | plan revisions (#229) that touch the target day or the day after (a session on them, or the phase, hours or targets of their week): applied, tuned or undone | yes, and while a replan is queued or running |
| `reply` | the newest reply to a report | yes |

Values, not `updated_at`, are compared: a sync that rewrites the same night or a rebuild of
the activity table starts nothing. Because the check reads the data, every write path counts
(syncs, the portal, the MCP, imports) without a hook in each.

**Wait**: a change waits until nothing changed for the collapse window (30 minutes by default,
see "Re-run collapsing" below), so three syncs in a row give one run, but at most three
windows (at least 30 minutes, `MAX_WAIT`) after the first change. A note or an
injury runs at once. The scheduler checks every 30 seconds and queues the coach schedule at
most every 5 minutes, so "at once" is within a few minutes. Before the day's fixed run,
changes for today wait for it (it reads them), except a note or an injury.

**Which task**: for tomorrow (after the evening run) `evening`; for today `injury` when pain
or an injury came in, `checkin` when the check-in did, else `morning`. Each keeps its own
model from Settings → AI coach. A task switched off falls back to `morning`. The run key is
`event-<target day>-<hash of the inputs>` (trigger `event`): one run per state of the data.
Nothing is queued while another advice run for that day is queued or running; it reads the
new data, and what comes in after its start is the next change. The start message tells the
model the day the advice is for and, for a new version, what came in (no model or provider
is named).

**Advice check** (`coach_runner.gate`, task `advice_gate`, the AI cost proposal): before a
new version is queued, a change in the sleep-check mark alone makes none (a fixed rule, no
cost), and otherwise one short call to the task's own model (a light one is recommended,
thinking off) gets the current advice, the kinds that changed and today's and recovery data,
and answers `RUN` or `SKIP` with a short reason. Like every call with a short answer it gets
room for 4,000 tokens (`model.SHORT_OUTPUT`): some models always think first, inside that
number, and only the tokens used are paid. `SKIP` keeps the advice for that state of the
data (stored in the `advice_triggers` state document, so it is never asked twice); the next
change asks again. A note, pain or an injury, the check-in and a reply are never held back.
Without a model chosen for the task, with its switch off, over the monthly budget, or on a
failure or an unclear answer, the run goes ahead as before. Each call is a `coach_run` row
with job `advice_gate`, so its cost counts against the budget and shows on its card under
Settings → AI coach → Tasks (Daily advice).

**Check-in and injury tasks.** Any check-in saved after the fixed 07:00 run starts the
check-in task, and any pain or injury logged for today starts the injury task.

**Limit** (#169): the tick box "Limit updates to n per day" (Settings → AI coach; stored as
`advice.limited` and `advice.max_runs` in the runner settings document, no database
migration). Default ticked with 2 (the AI cost proposal; before it 10); a number saved before
the tick box stays and counts (ticked). Settings saved before `advice_version` 2 that still had
the old defaults (10 updates, 5 minutes) move to the new ones (2, 30) once; a value chosen
otherwise stays. Ticked: at most n automatic runs per local day (0-1000; 0 switches them off).
Unticked: no daily limit, only the monthly budget stops runs. `triggers.max_runs(cfg)` is `None` without a limit and
`triggers.update_limit` describes it for the page and for `vibesynergy_coach_state`
(`update_limit`: `limited`, `max_runs`, `runs_today`). Runs with trigger `event` and #89's
new-signal re-runs (`signal`) count; the scheduled runs and "Update advice" do not. When the limit is reached and new data is waiting, the fixed rules give the advice
with the reason `limit`. With 0 the AI advice stays, marked "New data came in since this
advice was written".

**Mail only on a real change**: the first advice for a day is mailed; a new version is
mailed only when its colour, safety level or a session decision differs from the previous
valid version for that day (`daily_advice.real_change`). Otherwise `coach_run.harness.mail`
is `no_change`. So the 07:00 advice is mailed when it differs from last night's evening
advice for today, and the evening review is always mailed (the first advice for tomorrow).

## Why a plain model API and not an agent SDK

An agent SDK (a coding agent as a library) starts its own CLI as a
subprocess and brings its own file, shell and web tools, sessions and permission system,
and ties the runner to one provider.
VibeSynergy needs none of that. It needs exactly its own tools, called in-process with the
right scopes and audit, a hard per-turn budget check, usage per response for the monthly
cap, and something that runs inside the existing worker without Node or a CLI. A short
manual tool loop over a model API gives all of that in one module, and the model client is
one small protocol (`ModelClient.create`) with an adapter per request format, so another
provider is an adapter and tests run on a scripted fake with no network.

## Budget and safety

- **Per run:** no token limit of its own (see Guards): `max_turns` (default 40) is a
  last-resort backstop, and `max_output_tokens` in `[coach_runner]` sets a total only when
  given (it stops the run before the next call; it never cuts a response short).
- **The chat's tools** (#913, `coach_runner/chat_tools.py`): the model gets a fixed core of
  tools in full, plus what the active function needs; every other tool the chat may use is
  listed with one line and found and run in the same turn through `chat_tool_find` and
  `chat_tool_call`. The tool list does not change with a lookup, so the cache stays valid. Every
  MCP tool is in the chat's lists or has its reason in `chat.NOT_IN_CHAT`; a test fails for a
  new one without a place. The choice, the limits, the sizes and the cost are in [design/chat-tool-set.md](design/chat-tool-set.md).
- **Per chat turn** (#382): each tool result is cut at `chat_tool_result_chars` characters
  (default 8 000). A breakpoint on the last message before the new one lets the next turn
  read the conversation so far from the cache. The newest `chat_history_messages` messages
  (default 12) go in full; older ones are folded into a rolling summary by one extra call
  without tools (prompt: the KB article `coach-prompt-chat-summary`), its own `coach_run`
  row, after the session is free for the next message. Every way a turn ends (an error, a
  crash, stop, a server restart, a guard) closes its row with what it spent. Every chat turn
  is a `coach_run` row (job `chat`), so the monthly cap holds for the chat as for every run
  and is checked before every model call. The same holds per extra session (#382 step 3c):
  one running turn per session, and the monthly cap counts every session together.

- **Per month:** the cap (default **$95**, `[coach_runner] monthly_cap_usd`, the portal
  value wins). Cost is computed from every response's `usage` with the model's list
  price (`coach_runner/pricing.py`; a model without a listed price counts at the dearest
  one, to stop in time; a local server costs nothing, and another OpenAI-compatible API
  counts only the cost it reports itself in `usage.cost`). A streamed call asks every
  hosted provider for its usage (`stream_options.include_usage`); an answer that still
  comes without usage counts high, never as free: what was sent and what came back at
  about two characters a token, at the dearest known price, with a warning in the log
  (`model.with_usage`). Usage is stored after every turn, so a crashed run still counts. The cap is checked
  before each turn. At **80 %** and **100 %** VibeSynergy warns once per month by mail and in
  the log; at 100 % runs stop (recorded as `budget`) until the next month or a higher cap.
  The cap has a switch in the portal (`monthly_cap_on`, on by default): off, no run or chat turn
  stops or warns on it, the usage still counts, and the amount is kept for when it goes on again.
  The Console's own spend limit on the workspace is the hard backstop.
- **Idempotency:** `coach_run` is unique per (job, local date), or per event for insights.
  A finished run never repeats; a crash or a transient API error (429, 5xx, network) leaves
  it retryable once (two attempts in all); a permanent error (bad key, 400) is not retried.
- **Logging:** INFO only says which job ran, how it ended, turns and cost. Prompts, replies,
  tool arguments and results never go to the log. Each run is one audit row
  (`coach_runner.run`, actor `coach_runner`: job, status, turns, stop reason, cost, entry);
  every tool call has its own `mcp` audit row as usual.
- **API key:** stored encrypted in the `coach_runner` secret store, write-only in the page,
  never in a response, log line or audit row (only "set" and when it changed).
- **Signing in instead of a key (#399):** `coach_runner/signin.py`, with the OAuth steps in
  `core/oauth_pkce.py` (shared with RunSynergy's link). **OpenAI** uses the device code of
  its command-line tool (unofficial; may stop working): `POST /api/coach-runner/signin/start`
  asks for a user code and keeps the pending attempt (`signin_device_openai`, bound to the
  portal session, valid 15 minutes); the card shows the link and code and calls
  `POST /api/coach-runner/signin/poll` every few seconds (`waiting`, `linked`, `expired`, or
  a refusal as `denied`; checks run one at a time so a code is exchanged once). An ID token
  that comes with the tokens is verified (JWKS). A provider with a redirect flow
  (Anthropic, only with an installer's registration) uses authorization code with PKCE
  (S256), a fresh `state` and `nonce`, and comes back to `/auth/callback` (outside `/api`, so
  it checks the session itself; not in share mode). Tokens (`signin_<provider>`)
  are refreshed under the store's lock two minutes before they expire, and once when the
  provider refuses the current one; a refused refresh ends the link (audit
  `coach_runner.signin.expired`). **Unlink** revokes the refresh token where the provider
  has a revocation endpoint. The page learns only linked or not, when it was linked and last
  used. With an OpenAI key (`model.OpenAIClient`) the newer models go to the Responses API,
  paid per token (they call tools there only), and older ones to Chat Completions.
  A linked account wins over the key: OpenAI's token goes to the Responses API
  (`model.ResponsesClient` on the ChatGPT backend: `store: false`, `stream: true`,
  `instructions`, plain function tools, the account and app headers, no `max_output_tokens`;
  a field the provider names as unsupported is left out once), Anthropic's (only with an installer's own registration) to the Messages API as a
  bearer token. Runs on a linked account cost $0 here (`harness.billing` "plan"),
  do not count toward the monthly cap, and skip keep-warm.
  **OpenRouter** (flow `key`, openrouter.ai/docs OAuth PKCE): `start` keeps
  a pending attempt (`signin_login`: state, verifier, the portal session) and sends the
  browser to `https://openrouter.ai/auth` with `callback_url` (the portal's own https address
  plus `/auth/callback`; without an https address the card says `no_https_address`),
  `code_challenge` (S256) and `state`. The callback checks state and session (one use), and
  `core/oauth_pkce.exchange_for_key` posts code and verifier to
  `https://openrouter.ai/api/v1/auth/keys` for an API key. The key is kept encrypted
  (`signin_openrouter`), wins over a typed key, is billed per token like one (it counts
  toward the monthly cap) and is never shown; unlink forgets it (OpenRouter has no
  revocation for it). A sign-in or unlink drops the provider's kept model list.
  Setup and what each provider officially supports: [INSTALL.md](../INSTALL.md).

### Guards

A chat turn and a scheduled run have no token limit of their own (#382 step 3c): one
response may write up to the model's own output limit (from its provider's model list, else
the most the client asks, lowered to the limit the model names if it refuses), and never
more than the context window has left where its size is known. The OpenAI format sends that
limit when known and streams, so a long answer is not lost to a timeout; a call that times
out counts a high estimate (all it sent, plus the whole output asked) toward the monthly cap
and the run says its cost is unknown. Instead of limits, the loop is guarded
(`coach_runner/guards.py`):

- **Loops.** The loop stops, keeping what it made (a plain note `loop` in the chat; stop
  reason `loop` for a run) when the same tool call gives the same answer 3 times, the same
  tool error comes 3 times, or 5 rounds in a row change nothing. Progress is a real change:
  a new write (another tool or other arguments), a change in the plan concept being built,
  or a read that gives an answer not seen before; text is never progress, and answers are
  compared without volatile fields (times, durations, versions, the write's own id). In the
  chat a text-only answer that repeats earlier text of the turn stops it too.
  `chat_max_rounds`, `chat_function_max_rounds` (150 each) and `max_turns` (40) are a
  last-resort backstop.
- **Half outputs.** Text cut at the model's limit goes on as one answer, at most 3 times;
  then the turn ends with what there is and says so, never stored as done. A tool call cut
  at the limit is never run or sent back; the model redoes it in smaller steps (3 cuts in a
  row end the loop). A context window that runs full (its stop reason, or the provider's
  "too long" refusal) keeps what was made; the chat goes on once in a fresh request from
  the rolling summary, with what the turn did and the open concept (`context_full` when it
  runs full again).
- **A plan in the chat.** A "make my plan" turn ends only when its concept covers every week
  from start to goal (a week that has already ended does not count) and its last version is
  checked; if not, the turn goes on by itself. When that stops bringing it further, or
  anything else ends the turn first (the loop guard, the backstop, the monthly cap, an
  error), the note says why and how far it got (`plan_partial:<written>:<weeks>:<reason>`),
  with the concept kept open to go on with.
- **Scheduled runs.** Cut text goes on, a cut tool call is redone in smaller steps. A run
  that still ends on a cut, or breaks off, before any of its tools wrote anything fails and
  is retried; once its tools wrote (its entry, a plan revision) what they made stands: the
  run is never run again as a whole, and a report whose entry is written is not reported as
  failed.
- **Money.** The monthly cap is read fresh before every model call, so chat turns and runs
  in parallel cannot overrun it together; thinking tokens count as output as before.
- **A restart** (#422, `coach_runner/restart.py`). Every save of a running `coach_run` row
  stamps its owner (`harness.owner`, `host:pid`, and `harness.owner_since`). The row counts
  as running while that process exists, started before its stamp and saved the row in the
  last 30 minutes (a turn saves after every model call; a longer silence is a hung turn); a
  row without an owner on this host counts only while saved in the last 15 minutes. Anything else is an orphan and blocks nothing.
  `vibesynergy update` waits up to 15 minutes for a running turn (`--no-wait`, `--force`),
  and **Update now** is refused while one runs. On SIGTERM the service asks every turn to
  stop at its next safe point: a chat turn ends after its current model response and tool
  round, keeps its text and what its tools wrote, and notes `restart` (with a plan:
  `plan_partial:<written>:<weeks>:restart`, the concept kept open); its run row has that
  stop reason and `harness.restart`. A scheduled run that wrote nothing yet ends to be
  retried after the restart (that attempt does not count); one whose tools wrote records
  its result. After 60 seconds what still runs is stopped at once (the same notes; an athlete's own Stop in that time stays a Stop), within
  systemd's 90-second stop timeout. At the next start the service closes what the stop cut
  off (also an answer still marked running because the old process was killed) and goes on
  **once** with a function turn the athlete started, when its function is still active,
  its result not yet shown, its concept still open, the answer the last of its session and
  the AI coach available within the monthly cap: a new turn with a note to go on where it
  was, with the tool calls the stopped turn made and their answers (also those of the last
  round, which the model had not seen yet), so it repeats no write (the chat shows "Going on by itself after the restart" and the interrupted answer's
  note becomes `restart_resumed`). Otherwise the note becomes `restart_kept` ("ask me to go
  on"). A continuation is never continued again. A scheduled run left running that already
  wrote is marked done; one that wrote nothing is retried by its job as before.

`chat_max_output_tokens`, `chat_max_input_tokens`, `chat_function_max_output_tokens`,
`chat_function_max_input_tokens` and `max_output_tokens` may still be set in
`[coach_runner]`; they default to no limit.

## Contact window (#119)

Settings → AI coach → **Contact window** (default 07:00–23:00, local time; stored as
`contact` in the runner's settings) says when any AI coach may reach the athlete. The
runner always runs at its scheduled time and writes its entry; outside the window
`report.send` keeps the report in the outbox (`coach_runner/contact.py`, store document
`contact_outbox`) instead of sending its notice, push and mail, and the run shows "The
report waits for your contact window" (`mail_error` `waiting for the contact window`). The
service job `coach_contact` sends the outbox once the window opens: per advice day only the
version that is current then, and it sets the run's `mailed_at`. A failed run's notice
waits the same way; sending again by hand does not. Today's red advice from a hard rule the
athlete's own report set off (illness, a red-flag note, pain 7/10 or more, an injury that
changes how he moves) is the one exception and goes out at once. The default start
matches the default 07:00 advice run; with a later start the run still runs at 07:00 and
only its delivery waits. Details and the decisions: [AI_HARNESS.md](AI_HARNESS.md#contact-window-119).

## Replies and approvals

Each coach entry on the Coach page has a reply box; the mail links to the report page with
the same box. A reply saves at once and can be changed until the coach has read it. The next
run (morning, evening or weekly) gets every unread reply in its start message and marks
them read afterwards. An explicit "akkoord" or "ja" on a concrete proposal counts as
The athlete's approval for that change (ICU-4): the coach carries out only that proposal and
quotes the reply in its entry. When the reply is ambiguous it does nothing and asks.

**Answer in the thread (#606).** A reply also gets its own short answer from the AI coach,
in the same thread, on the task "Answer to your reply" (Settings → AI coach → Tasks, Daily
advice; recommended: a light model). It is one model call without tools, a `coach_run` row
of its own (job `reply`, run key `reply-<id>`) on the existing queue: queued when the reply is
saved, and from the scheduler tick as a safety net. It reads the task's context (the base,
the day thread, the replies, the plan horizon, the athlete's recent words), the report and the
thread under it, and writes text only: a change or an approval still waits for the advice
run the same reply starts, and the answer says so. The advice check does not hold that run
back (a reply never is). The answer is stored as a reply of the author `coach`; it is not an
"unread reply" and does not start a new version of the advice. A reply with an answer can
no longer be changed. No model is chosen in code: without one for the task, with the task
switched off or over the monthly limit, a reply is read by the next advice run only, as before.
A run answers the reply its key names and stores the answer only while that reply has none, so
a reply is answered once; a failed call, or a text the model did not finish, stores nothing.
The reply, the report and the context reach the model as data in the message, never as
instructions.

## Garmin multisport workouts (brick, duathlon, triathlon)

A combined workout is planned as its parts, one session per sport on the same day, linked by
the slot `ms<n>-<sport>` in order: `ms1-swim`, `ms2-ride`, `ms3-run` (#74). A letter after
`ms` (`msb1-run`) starts a second one that day. With Garmin delivery on for every sport in
it, VibeSynergy sends it as one Garmin multisport workout: a segment per sport with the
transitions, the swim as open water. The parts go separately as well. A brick without slots
still works: a run with "brick" in its name and that day's ride.

## Switching from the routines to the API

1. With your AI provider (Anthropic (Claude), OpenAI, Google (Gemini), xAI (Grok),
   OpenRouter, another OpenAI-compatible API or a local server): make an API key for VibeSynergy, in its own workspace or
   project with a monthly spend limit when the provider offers one. A local server or
   OpenAI-compatible API needs its address, and a key only when it asks for one; OpenAI and OpenRouter can also be linked with **Sign in**.
2. In VibeSynergy, Settings → AI coach → Coach via API → AI providers: paste the key under its
   provider (it is never shown again; a key in another provider's form is refused), check
   the monthly limit, switch it on.
3. Under Tasks, choose a main and a helper model per group, or use **All tasks at once** for
   the recommendation or one model for everything (see "A model per task" and "Model list and thinking level"
   below).
4. Turn off the routines in your AI app that do the same jobs ("Coach
   ochtend", "Coach avond", "Coach weekreview"). Otherwise both
   run: the entries stay single (same idempotency keys) but you pay twice and get two
   messages.
5. Watch the first day: Settings → AI coach shows the last run per job and this month's usage.

Switching back: switch it off in VibeSynergy and turn the routines on again.

## A model per task (#421)

Settings → AI coach → Tasks shows the tasks in five groups (`settings.GROUPS`, #1058): Chat,
Daily advice, Training plan, Reviews and races, Background. A group has a **main model** and,
where it helps, a **helper model** for its heavier tasks. In the chat the main model also
calls the helper in; in the other groups the helper simply runs the tasks named under it.

A run always reads its own task's choice (`tasks`); a group is a way to choose. Choosing a
group's model writes it to every task of that role that follows it, and keeps the choice in
`group_models` (`"chat.main"` and so on), only so the page can tell which task differs. Without
a kept choice, or when no task runs on it any more, a group shows what most of its tasks run
on (`js/model_groups.js`), so an update changes nothing that runs. A task with **Own model for
this task** on differs and is left alone; **No own models in this group** brings it back. The
thinking level "As advised per task" gives each task its own recommended level.

A model choice, of a group or of one task, has three controls that belong together: the **provider** (the seven, in the fixed order; only the ones set up can be chosen,
the others say "not connected"), the **model** (a dropdown of that provider's fetched list,
below) and the **thinking level** (only the levels that model takes; hidden when it takes
none). A change saves at once. The rows are the registry's tasks plus the chat's own lines
(`settings.CHAT_TASKS`): **Chat** (`chat`, an ordinary turn), **Chat: helper model**
(`plan_chat`: a function the athlete starts to make or reshape the plan, from its first
turn) and **Chat summary** (`chat_summary`, the rolling summary). The code task `catch_up`
runs no model.

**Recommendation.** `settings.RECOMMENDED` holds, per task, a kind of model (light: fast and
economical; medium: balanced; heavy: most thorough) and a thinking level. It is product
configuration: shown as one quiet line under the task's controls, used for the suggestion in
the model dropdown, never applied by itself. The kinds for the morning, evening and
insight tasks follow [MODEL_COMPARISON.md](MODEL_COMPARISON.md). The line says so, once and
without blocking, when the chosen model is of a lighter kind or the thinking level is lower. A model's kind
(`catalog.kinds`) comes from its family or tier in the id (Haiku, Sonnet, Opus; Luna, Terra and
Sol, Astra; Flash-Lite, Hydrogen and Neon, Carbon; mini, nano, the fast variants), else in a
list with prices (OpenRouter) from its price within the list; where neither tells, the model
has no kind. The suggestion (`catalog.suggest`) comes from the chosen provider's own list: the
newest of the kind, or the nearest kind the list has (`NEAREST`; Grok names tell no kind, so
there it is the newest model with the task's thinking level). A local server or another
OpenAI-compatible API gets no such guess. In a list with models of many makers (ids as `maker/model`) the known makers go first
(`KNOWN_MAKERS`). The suggestion is never an extreme tier (a `max` or `ultra` variant, deep
research, a `-pro` tier of a family that is not itself called Pro), a model for another purpose
or closed to new users, a `:free` variant, or a model priced at more than twice the cheapest of
its kind in the same list (`catalog.extreme`, `DEAR_FACTOR`); such models keep their kind and
can still be chosen. The line names the suggested model with the level it takes
(`resolveLevel`); without a suggestion it names the kind.
Every task of a role has the same recommended kind (a test holds this), so one model fits it.
**All tasks at once** sets every task to one model, or everything to the recommendation: the
newest model of the recommended kind in the chosen provider's list, with the recommended
thinking level fitted to the model. **Back to the recommendation** does the same for one
group. They show what would change first and save only on **Apply**.

**No model chosen.** No model is named in code. A new install (no saved settings) starts
with no provider and model on any task; `settings.chosen` is false, the overview lists the
tasks still to choose (`unchosen`) and each such row shows its summary as "Choose a model",
with the suggestion preselected in the dropdown and marked "(recommended)" (`catalog.suggest`:
the newest model of the recommended kind) and **Use this model**; nothing is saved until the
athlete confirms or changes it. A task whose choice has no model is claimed once as
`skipped` with `stop_reason` `no_model` and the plain line `settings.NO_MODEL`, logged once,
so the scheduler does not try it every tick; once a model is chosen while its time window is
still open, it runs after all (`runner.may_retry`). The chat says the AI coach is not set up.
Settings saved before this rule (a saved document without `choice_version`) keep running on
what they ran on: where nothing was chosen that is `settings.LEGACY_MODEL` on Anthropic, the
one model id left in the code, used for those installs only. Saving such a document does
not mark it, so it keeps loading as before; a new install's document gets `choice_version`
on its first save.

**Upgrade from the model levels.** #382 step 3c had three model levels (light, medium,
heavy) that tasks pointed to. The first load after the update rewrites the stored settings
once (`settings._upgrade`, marked `tasks_version` 2) and changes nothing that runs: a task
that pointed to a level gets exactly that level's provider, model and thinking level as its
own; a task with its own choice keeps it; a task saved before the levels keeps what it ran
on; **Chat: helper model** gets the heavy level's and **Chat summary** the light level's. The
thinking level each task ran on is stored as it is (`effort` in `[coach_runner]` included),
so a later change of `effort` changes nothing an upgraded task runs on. A model name that
version did not know ran on its one model and still does; a model saved without a provider
ran on Anthropic. The old level names (also `standard`) are read once and the levels are
dropped. The upgrade reads and writes the document under its lock (`settings._locked`, as
every save does), so a save made meanwhile is upgraded, never overwritten. `chat_message.level` went in migration 0097.

**The chat.** An ordinary turn runs on **Chat**; a function the athlete started that
declares `plan_chat` ("make my plan") runs on **Chat: helper model** from its first turn; a
function the AI coach started stays on the chat's model. The AI coach may call
in the helper model through its own tool `chat_plan_model` when a request needs hard weighing;
code never decides that from the message. The helper finishes the same answer. Until its first
words the line under the answer says that the chat is looking further. When it runs on
the same provider with the same thinking setting (and, with thinking, the same model), it goes on
in the same tool loop. Otherwise the other client would get parts it does not take (thinking
blocks, cache hints) or miss one it needs, so it gets a request of its own: the conversation, and
in plain words what the answer says so far and what the tools did (`hand_over`): every write, so nothing is
saved twice, and the last look-ups that fit; lab results and files are left out, the helper reads
them itself. A turn that starts anew because its context ran full is told of its writes the same
way. What the tools answered stands in a block of its own, marked as information. A thinking block is signed together with the system
prompt and the tools before it. A question in an active function therefore changes neither,
and when a function starts or ends within the turn the earlier thinking is left out
(`guards.drop_thinking`); without that the provider refuses the next call. The run row keeps the task (`harness.task`, with
`harness.raised` when the AI coach moved within the turn, `harness.raise_next` when from the
next turn, and `harness.segments` with each model's tokens and cost when a turn ran on two; `harness.speed` holds
the seconds until the tools and the prompt are there, `tools_s`, until the first model call, `ready_s`, and until the first words, `first_words_s`);
the cost report groups by task and model and splits such a turn over both. The rolling
summary runs on **Chat summary**, or on the chat's own model when that cannot run (none
chosen, no key), with a warning in the log. Nothing a model reads names a model or a
provider.

## The fallback model (#1062)

One general setting (Settings → AI coach → Tasks → **Fallback model**; `fallback`: provider,
model, thinking level; off until chosen). When the provider of a task gives an error, or it is
signed out, the call is made again on this model (a provider that is only busy is first asked
once more after its `Retry-After`, or 2 seconds; not when that is over 10 seconds), and the rest of that run or chat turn stays
there. The next one starts on the task's own model again. It holds for the chat, every run and
the single calls (`runner._client` wraps the client in `coach_runner/fallback.py`); keeping a
cache warm never falls back.

No fallback where the provider is not at fault: the conversation does not fit the context
window, the request asked for more output than the model gives (it is made again with the limit
named), the model declines, the athlete stops the answer, or the monthly budget is used up. A
fallback equal to the task's model is not tried. When the fallback fails too, the error names
both.

The request is rewritten for the other model: its name, thinking options and output limit, no
pictures for a model that does not read them, and the tool loop so far in plain words, since
signed thinking and tool calls belong to the model that made them. That includes everything the
turn read, also lab results: the fallback answers with the same data as the chosen model. Tools that ran are not run
again. Without a level of its own the fallback takes the task's, fitted to what it can do. The
cost of the failed call counts under its own model, and the cost report splits the run over
both. A call that only reads a picture does not fall back to a model known not to see them.

It is always said, with why (usage limit reached, busy or over its limit, refused, no answer,
something else):
under the chat answer and among the notices for two days (one line per pair of models, with how
often), where a tap shows which model failed and which took over, and in the run log
(`harness.fallback`). The tap and the run log also give the provider's error `code`, `resets_at`
when it names a moment, `retried`, and `paid` (the fallback is not part of a signed-in plan); the
provider's own words are not kept. A signed-in plan can have a limit per linked app that is
reached while the plan itself has room.

## Model list and thinking level (#295, #291)

**Model list.** Settings → AI coach → Tasks picks each task's
model from the provider's own list
(`coach_runner/catalog.py`), fetched with the athlete's key from the provider's model-list
endpoint: Anthropic `GET /v1/models` (through the `anthropic` SDK); Google its own
`GET https://generativelanguage.googleapis.com/v1beta/models` (the key as the
`x-goog-api-key` header, paged, only models with `generateContent`, with its `thinking`
flag); OpenRouter `GET https://openrouter.ai/api/v1/models` (only models whose
`supported_parameters` hold `tools` and that write text, with their `reasoning` and
`pricing`); and `GET {base}/models` in the OpenAI format for OpenAI, xAI,
another OpenAI-compatible API and a local server.
Every list request has a time limit and follows no redirect, so a key goes only to its own
provider's address. The list is kept in the runner's
encrypted store for 12 hours (`catalog.TTL`); the page fetches an older list again once per
page load, and **Refresh model list** under each provider fetches it at once. A failed fetch
keeps the last list with the error and its time, and counts as a try for the same 12 hours.
Before the first fetch there is no list (`source` "none"; no list is written into the code)
and the page says so; free typing always works, for a server without a list. A sign-in or
unlink drops the provider's list, so it is fetched again with the new access. Models in an
OpenAI-format list that cannot chat (embeddings, speech, images) are left out. Newest
first, with the provider's display name where it gives one; a chosen model that is no longer
in the list is marked. On save a changed model must be in the provider's fetched list (no
list: any name); a model that left the list since does not block saving the rest. The key
goes only to its own provider and is never in a list, an error, a log line or a response.

**Thinking level** ("Denkniveau" in the Dutch screen; `reasoning` in the code) per model
level, and per task with its own model: `off`, `low`, `medium`, `high`, `xhigh` or `max`
(Uit, Laag, Middel, Hoog, Extra hoog, Maximaal), stored with its provider and model (`""` is
the default). What a model takes comes from Anthropic's list (`capabilities`: effort levels
with adaptive thinking, or a thinking budget) and OpenRouter's (`reasoning.supported_efforts`,
highest first, `null` for any; `none` is `off` unless thinking is `mandatory`; `minimal` has
no place on the scale). Google's list says only whether a model thinks, and the OpenAI
format lists ids only, so `catalog.REASONING_HINTS` is the one documented mapping: OpenAI's
`o*` and `gpt-5*` models (not `*-chat`) take `reasoning_effort` low, medium and high;
Google's (ai.google.dev thinking and OpenAI compatibility) `gemini-2.5-flash*`
off to high, `gemini-4-neon*`/`gemini-4-hydrogen*` low to xhigh, `gemini-3-pro*` low and
high, other `gemini-*` low to high (a Gemini model that does not think has none); xAI's
`grok-3-mini*` low and high; and a Claude model missing from the list keeps the rule from
before the lists (Haiku 4.5 a budget, the others the effort levels). A model with neither
has no setting and the page hides it. Sent as:

| Model takes | Request |
|---|---|
| effort levels (Claude) | `thinking: {type: adaptive}` and `output_config.effort` |
| a thinking budget (Claude) | `thinking: {type: enabled, budget_tokens}`: low 1024, medium 4000, high 8000; `off` sends none |
| `reasoning_effort` (OpenAI format) | `reasoning_effort`; OpenAI also gets `max_completion_tokens` instead of `max_tokens`; Google gets `none` for `off` |
| OpenRouter | `reasoning: {effort}`, `none` for `off` |

**Another OpenAI-compatible API** (`compatible`): any service or gateway with `POST
{address}/chat/completions` and tool use. The address is the part before `/chat/completions`
(pasted with it, that end is dropped). Its models show the thinking levels known for their name,
also as `maker/model`, sent as `reasoning_effort`; an unknown name has none. A saved key belongs to
its server: another host removes it, and a changed address drops the kept model list.

**Google (Gemini)** runs through its OpenAI-compatible endpoint
(`https://generativelanguage.googleapis.com/v1beta/openai`) with the same client as OpenAI,
since that endpoint takes tools and `reasoning_effort`. Gemini 3 wants the thought
signature of a tool call back on the next call of the same loop: the client keeps a tool
call's `extra_content` and sends it back unchanged. Thinking tokens count as output (Google
leaves them out of `completion_tokens`; the client takes `total_tokens` minus the prompt).
Prices are Google's list prices in `pricing.BY_MODEL` (an unknown model gets the dearest).
**OpenRouter** runs through the same client at `https://openrouter.ai/api/v1`; an answer's
`reasoning_details` go back on the next call of the same loop, and the cost OpenRouter
reports per answer (`usage.cost`) counts as it is, else the list price from its model list.
Within a chat turn a switch to another model of the same provider is refused while either
thinks, as with Claude (a thought signature belongs to its model).

A level the model does not take is fitted down to the nearest one it does (`catalog.resolve`),
so a stored choice never fails a run. Defaults per task: `medium` for the morning and evening advice, the injury check, the check-in reaction
and the chat, `low` for the line under a public activity, `high` for every other task. An
`effort` in `[coach_runner]` of config.toml is every task's default
instead, as before. The level is not part of the shared cached prefix: the tools and system
blocks are byte for byte the same at every level (a test checks it). Each run keeps its level
in the run log (`harness.reasoning`) and the cost report groups by task, provider, model
level and thinking level.

## Full AI mode (#844)

One AI coach that follows the athlete all day; the design and what is built is in
[design/full-ai-mode.md](design/full-ai-mode.md). Code: `coach_runner/full_ai.py`; tests:
`tests/test_full_ai.py`. Off by default; the athlete switches it on under Settings → AI coach.

- **What the portal shows** (`query/full_ai_page.py`, `portal/static/js/full_ai.js`, tests
  `tests/test_full_ai_page.py` and `tests/test_full_ai_browser.py`): the card on top of
  Settings → AI coach (`full_ai` in `GET /api/coach-runner`: the state, who the AI coach is,
  and why it cannot be switched on); an icon in the main chat (`full_ai` in
  `GET /api/chat`: `off`, `active` or `away`); and on the Coach page the changes of the last
  four weeks with Undo (`GET /api/coach/full-ai/changes`, never in a share link).
- **Setting** `full_ai` in the runner settings: `on`, `holder`, `level` (`ask`, `days` or
  `plan`), `messages_per_day`. Only the portal's settings route writes it, no MCP tool.
- **Holder:** the AI coach inside VibeSynergy (it must be on) or a connected AI app with
  `coach.write`. It must have the role Primary AI coach; "My own agent" is refused.
- **While active** the holder handles every task (`handler.of`), over the handler saved per
  task. Off, or without the role, the saved handlers apply again.
- **Away:** a connected holder without a call for 3 hours, or that lost its access. The
  athlete gets one alert inside the contact window and none when it is back; the fixed rules
  give the advice and no API run starts in its place.
- **Plan changes by itself** (`query/full_ai_changes.py`, tests `tests/test_full_ai_changes.py`):
  the holder's session, week and target calls inside the plan horizon apply at once when they
  fit `level` and the checks; otherwise they become a proposal with `held_because`. `days`
  covers sessions (move, swap, ease, shorten, skip, fill a slot, longer within the week's
  target) and the week note; `plan` also a week's target, hours and phase, within the
  athlete's hours. Held back: what the athlete set, edited or approved by itself, the sessions of a week he agreed to, what he
  undid or rejected before, race days, days he does not train, sports a limit pauses, a
  finished or past session, a session without a length, the safety floor and a running
  revision. The floor is read from the diary, so for a day after the holder wrote there itself
  only an easier session applies at once. Each change is stored in
  `plan_chat_change` (`kind` `full_ai`) with its Undo under Waiting for you, and in the coach
  feed (`meta.full_ai`). Everything is read again on every call, so switching the mode off
  stops the next change of a run under way.
- **Weeks beyond the plan horizon** (`query/full_ai_season.py`, tests
  `tests/test_full_ai_season.py`): at level `plan` the holder submits a concept plan of its own
  (`vibesynergy_plan_concept_submit`) without asking, as one plan revision with one Undo
  (`cause.full_ai`). All or nothing: it applies only when every change lies after the horizon,
  no plan-check finding is open or asked, and the same limits hold for the whole result (what
  the athlete set or edited, undone and rejected changes, race days, days off, paused sports,
  the safety floor, each sport within its week's target, each week within the athlete's
  hours). Otherwise it stays a concept with `held_because`, for the athlete to apply.
- **What stays with the athlete**, at every level: races, builder settings, a released replan
  and changing or ending a limit become a proposal, also with `requested_by_athlete`;
  `approval_id` is refused. He approves with a tap or in the chat: `athlete_confirmed` with
  `confirmation` `chat:<id>` carries out the proposal when that message is a short yes that
  directly answers a message that shows this proposal (`proposal` on `vibesynergy_chat_start`
  or `vibesynergy_chat_reply`), and exactly this change was its only open proposal. Words
  the app passes along do not count, also not `confirm_sports` on a limit. Publishing, showing or deleting media, deleting a note,
  replacing a knowledge-base article and starting a paid
  run are refused. His public texts, check-in, sleep mark and strength weights are open only while a
  message of his in the main chat waits for its answer, and what he answered himself for a day
  stays. Changing a note and "this complaint is over" are his; a milder score for an open
  complaint needs that number in his waiting message.
- **Messages it starts** (`coach_runner/chat_start.py`, tool `vibesynergy_chat_start`, tests
  `tests/test_chat_start.py`): only the holder, checked on every call. The message goes into
  the main chat; the push (channels of "Messages from your AI coach") is a fixed line without
  details and opens the chat at that message. At most `messages_per_day` a local day. A second
  message about the same subject is refused until the athlete has written again. Outside the
  contact window the message is stored and one push waits. Asking for `urgent` lets one
  message a day past the maximum and the window, only when today's stored advice meets the
  window's own urgent exception. `changes` attaches the AI coach's own plan changes with their
  Undo; such a message is stored even past the maximum, then without a push, and tells each
  change once. A started message never counts as the answer to a message
  of the athlete. The AI coach inside VibeSynergy is shown the tool in the day's advice tasks
  while it holds the mode, so its cached prefix changes when the mode is switched.

## Prompt caching (#260)

Code: `coach_runner/caching.py`; tests: `tests/test_prompt_caching.py`. Most runs are hours
apart (morning, check-in, evening, insights), so with the default 5-minute cache almost every
run wrote its large stable start again, and a cache write costs more than plain input. The
model API keeps no session: every call sends its context again and a cache hit needs the
start of the request to be byte-identical. So the design is one shared, stable start, kept
for an hour, and continuity through memory rather than one long transcript.

**One shared prefix per family.** Every call starts with the tool definitions (sorted by
name), the MCP guide and the athlete's stable context (`context.PREFIX_BLOCKS`: profile,
thresholds and notes; the communication rule; the coach memory). Nothing in it changes per
run or per day: no date, run id or fresh data (the races, which depend on the day, moved to
the `race_calendar` block). Two families: `coach` (every task but the insight, with the tool
set of all coach tasks together) and `insight` (its own small tool set without private tools,
INS-2; it has its own model, and a cache never crosses models). A test checks that the
prefix is byte-identical across tasks and days.

**Breakpoints** (Anthropic, at most four, the longer TTL first): (1) the end of the shared
prefix; (2) the end of the task's prompt with its harness rules; (3) the moving breakpoint at
the end of the conversation (top-level `cache_control`, 5 minutes), so each turn reads the
turns before it. After them comes the run's own context in the start message: the day, the
safety block, recent words, the day thread, replies and the rest of the chain.

**Continuity through memory.** Each run writes its decisions to the coach log and the coach
memory; the next run gets them back in compact form (the memory in the prefix; the day
thread, recent reports and recent words after it). That reads like one ongoing conversation
at a fraction of the cost of one growing transcript, which every call would read again in
full.

**TTL** (Settings → AI coach → Advanced): "automatic" (default) chooses per prefix from
the start-to-start gaps of the last 14 days of runs on the same model: a 1-hour write costs
2x the input, a 5-minute write 1.25x, a read 0.05x to 0.1x (`pricing.py`); the 1-hour cache
wins when enough runs follow within the hour but not within five minutes. With fewer than
five measured gaps on that model it looks at the gaps on any model, so a change of model does
not start over (#913); with too few of those it is 1 hour. The task's prompt block follows its own task's gaps and is
never longer than the prefix (a 1-hour entry may not follow a 5-minute one). "1 hour" and
"5 minutes" fix it.

**Keep warm** (Anthropic only; on by default, `caching.keep_warm`). On every scheduler tick,
up to 10 minutes before the 1-hour prefix expires, the runner checks: inside the athlete's
active hours (the contact window's times); a next call expected within the next hour (a
scheduled report of that model, a queued run, or runs at this time of day on at least half
of the last 14 days); and one cache read of the prefix cheaper than the expected saving on
writing it again (`chance x (1-hour write - read)`). Then it queues a `keep_warm` call: the
same tools and shared system with a one-character question and `max_tokens` 0, sent without
streaming. It bills one cache read and refreshes the lifetime. It is a `coach_run` row (job
`keep_warm`), so it counts toward the monthly limit; it is skipped when the prefix changed
since. The report shows its cost against the write cost it compared with, and how many were
followed by a run within the hour.

**The prefix is rebuilt only when its content changes**: new thresholds, an edited note or
memory, another guide or tool set (a release). Every run stores a fingerprint per part in
`coach_run.harness.cache`; the report lists when the prefix was written again and which
parts changed.

**Re-run collapsing.** New data for the advice waits until it has been quiet for the
collapse window (Settings → AI coach, `advice.collapse_minutes`, default 30 minutes,
1 to 60) and at most three windows (at least 30 minutes) after the first change; sleep, HRV
and a check-in that come in close together make one update after the last data. A wider
window collapses more re-runs at the cost of a later update. The daily maximum of
updates still holds (#90, #169).

**Model per task.** Each task runs on its own model in Settings → AI coach. A light model
for the check-in reaction or the insight is cheaper; the report shows the cost per task and
model.
A cache never crosses models, so tasks on another model do not share the prefix.

**Per provider.**

| Provider | What VibeSynergy controls |
|---|---|
| anthropic | explicit breakpoints, the 5-minute or 1-hour TTL, keep warm |
| openai | automatic prefix caching; a stable prefix and `prompt_cache_key` ("vibesynergy-coach") so the calls land on the same cache; no keep warm (the provider sets the lifetime) |
| google | automatic (implicit) prefix caching; a stable prefix; cached tokens are booked as cache reads |
| xai | automatic prefix caching; a stable prefix and the `x-grok-conv-id` header with the same key; no keep warm |
| openrouter | the model's own provider caches where it can; a stable prefix; the reported cost includes it |
| compatible | what the service caches itself; a stable prefix |
| local | the server's own prefix or KV cache; with "Cache hints for the local server" on, `cache_prompt: true` (llama.cpp) and `keep_alive: "60m"` (Ollama); off by default because a server may refuse unknown fields |

OpenAI-format usage reports `prompt_tokens_details.cached_tokens`; the runner books those as
cache reads, so the hit rate shows for those providers too as far as they report it.

**Report.** Settings → AI coach → Advanced (without amounts, #1068), and `vibesynergy_model_runs` with
`model_id="ai_coach"` (default the last 30 days): per task and provider the runs, input,
cache write and read tokens, cost and hit rate (the share of the prompt read from the
cache), the keep-warm calls with their cost and estimated saving, and the prefix rebuilds.

## Costs

What a run costs depends on how many tools the coach calls and how long it thinks. A
morning or evening run is roughly 10–20 turns: the cached prefix (tools, guide, stable
context and prompt, about 20 000 tokens) is read on every turn and, with the 1-hour cache and
keep warm (#260), written far less often than once per run, each turn adds a few
thousand tokens of tool results and one to two thousand tokens of output. That comes to
roughly $0.40–1.00 per daily run, a little more for the weekly review and $0.10–0.30 per
insight: around $40–80 a month at two daily runs, a weekly review and one insight a day.
Updates of the advice during the day (#90) cost like a daily run each; Settings → AI coach
shows what the daily maximum costs at most.
Settings → AI coach shows the real figures for the month. Lowering `[coach_runner] effort` to
`medium` is the first lever if it runs close to the cap.

## Deploy

After an update: `uv sync --frozen`, `uv run vibesynergy db upgrade`, then restart. The
runner stays off until switched on in the portal.
