# VibeSynergy MCP: interface specification

Status: the specification, with what is built marked. "Implementation status" below and
the "As built" lines say what the server offers; where a tool section gives the design's
parameters, the tool's own description and input schema (`tools/list`) decide.
This is the contract between VibeSynergy and any AI client (Claude,
ChatGPT, OpenClaw, Hermes, local LLM clients). The portal uses the same query layer, so
everything the MCP can answer, the portal can show and vice versa.

---

## Roles per connection

More than one AI coach can work under the same harness (#118). Every connection (an app
approved over OAuth, a personal token, the AI coach inside VibeSynergy) has a role, set in
Settings → Sharing → Coach apps and stored in `coach_role`. Rights hold per role, never per
provider or model, and the server enforces them for every write tool
(`vibesynergy/mcp/roles.py`, `WRITE_POLICY`); scopes still apply on top.

| Role | Coach entries | Plan tools (`vibesynergy_plan_*`) | KB, memory, publish, harness run, race priority |
| --- | --- | --- | --- |
| `own`: the athlete's own agent | approved; a daily entry is the daily advice | written directly (`plan.write`) | allowed |
| `primary`: the primary AI coach (exactly one; by default `coach-runner`, the AI coach inside VibeSynergy) | its daily entry is the daily advice | with `approval_id`: written; without: stored as a proposal, except a horizon fill or a change agreed in the chat (below) | allowed |
| `advisory`: an advisory AI coach | notes and assessments; a daily entry is a **second opinion**; no `public_insight` | stored as a proposal (`plan.propose` is enough), unless the athlete agreed in the chat and allowed the app to apply that (below) | refused (use `vibesynergy_kb_propose_change`, a note) |

- **Defaults.** A local caller (stdio, the portal) is the athlete. Apps and tokens that
  were connected before roles existed keep `own`. A connection made later is `advisory`
  until the athlete chooses. Giving `primary` to a connection takes it from the one that
  had it (that one becomes advisory); taking it away gives it back to `coach-runner`.
- **Refusals.** A write outside the role is a tool error the model can act on:
  `Refused by this connection's role (advisory AI coach): vibesynergy_kb_upsert is not open
  to an advisory AI coach … Instead: suggest the change with vibesynergy_kb_propose_change`.
  Nothing is stored; the audit log has outcome `refused: …`.
- **Proposals.** A plan tool that is not approved answers `{"status": "waiting",
  "proposal_id", "link", "written": false, "proposal": {id, tool, arguments, reason, summary,
  status}, "note"}` (#319). `link` is the portal path to that one proposal
  (`#/inbox?proposal=<id>`, after `meta.portal_url`): tell the athlete; he signs in as usual
  and approves it there. There is no link that approves by itself. The athlete approves or rejects
  it under Waiting for you (`POST /api/plan_proposals/<id>/approve|reject`); approving
  carries the stored call out in the proposer's name and copies it to intervals.icu. A
  proposal that could never be carried out (unknown session, steps not understood) is
  refused when it is made. The same open proposal is not stored twice.
- **Standing approval: filling the horizon.** The primary AI coach's
  `vibesynergy_plan_session_set` without `session_id` is written directly, without
  `approval_id`, when the slot it fills (that day and `slot`, or that day and sport) never
  held a session (a skipped one counts as held), the day is inside the plan horizon
  (`vibesynergy_coach_handbook` `connection.plan_horizon`: `days`, `from`, `through`; #229)
  and the plan week of that day has a note
  (a week note is written by the athlete or with his approval). Everything else (changing,
  moving, skipping, week notes, targets) needs the reference. Not for an advisory AI coach.
- **Agreed in the chat (#319).** Per app the athlete can switch on "May apply plan changes I
  agreed to in the chat" (Settings → Sharing → Coach apps, `POST /api/mcp/chat_apply`; off by
  default, only in his portal, audit `coach.chat_apply.set`). For such an app (primary or
  advisory, `plan.propose` is enough) `vibesynergy_plan_session_set`, `_move`, `_skip`
  (also `put_back`), `vibesynergy_plan_week_set` (note and targets) and
  `vibesynergy_plan_target_set` take `athlete_confirmed: true`, `confirmation` (the athlete's
  own words of agreement, at most 200 characters; required with `athlete_confirmed`) and
  `idempotency_key`. The change is then applied at once: `{"status": "applied", "written":
  true, "change_id", "version", "replay", "confirmation", "link": "#/inbox?change=<id>",
  "undo": {"how", "call"}}`. One call is one change, applied once: the same key (or, without
  a key, the same call the same day) returns the first result with `replay: true` and changes
  nothing; the same key for another change is refused. The plan version and the coach feed's
  "Plan change" say "agreed in chat with <app>" with his words (`meta.chat`); Waiting for you
  lists it with Undo (`POST /api/plan_chat_changes/<id>/undo`). It stays a proposal, with
  `held_because`, when the setting is off (`setting_off`), the words are not a clear yes
  (`not_yes`), the change is season planning (`season`: a week's phase, kind or hours;
  `beyond_horizon`) or in the past (`past`), a weekly target goes up (`target_up`), the day's
  safety floor rules it out (`refuse`, or `flag` for a hard session; `safety_unknown` when
  it cannot be read), or a plan revision is running (`revision`). Skipping a session is never
  held back by the floor. Races, builder settings, thresholds, the knowledge base and
  `vibesynergy_plan_revision_revert` and `vibesynergy_plan_replan_apply` are never applied from a chat (`tool`).
  A stored change of the kind `full_ai`, which an AI coach once made by itself, stays in the
  history and can be undone.
- **Approval reference.** `approval_id` on the plan tools:
  `proposal:<id>` (approved by the athlete) or `reply:<id>` (his reply to a coach entry
  with an explicit yes such as 'akkoord' and no 'niet'/'no', question or condition), not older than 48 hours. A
  reference that does not hold is refused, never turned into a proposal. One approval is
  for one change and its COACH-5 follow-up writes in the same run (week note, targets,
  linked workouts); a later run cannot use it again for another change (#304).
- **Entries.** Each entry records `meta.harness.role`. Idempotency keys are per author
  (`morning-<date>-<author>`): a key another author used is stored as `<key>-<author>`; an
  advisory entry's key always carries its author. `vibesynergy_today` and the portal's
  advice carry `second_opinions` (each with `differences` and `disagrees`), and the
  primary's daily-advice tasks get them in the context block `coach_team`.
- `vibesynergy_coach_handbook` returns `connection`: `role`, `may`, `author`, `key_suffix`,
  `idempotency_key_example`, `writes_daily_advice`.

## App icon

When `[server] public_url` is set, `initialize` returns `serverInfo.icons` and `websiteUrl`
(MCP spec `2025-11-25`): PNG icons of 48x48 and 192x192 and the SVG (`sizes: "any"`), each an absolute
https address under `<public_url>/vibesynergy/icons/`. Without a public address no icons are
announced. The service serves these files, and `/favicon.ico` (also under `/vibesynergy/`),
without login and with a 30-day cache. Whether an AI app draws the icon, or looks up the
favicon of the connector's site instead, is up to the app.

## Implementation status

**Built:** read and action tools, 8 prompts and 5 resources, in
`src/vibesynergy/mcp/server.py` over the query layer in `src/vibesynergy/query/`.

- Coach handbook: `vibesynergy_coach_handbook(include_protocol=true)`
  (`read`) is the first call for any AI that coaches. It returns the provider-neutral coach
  protocol ([COACH_PROTOCOL.md](COACH_PROTOCOL.md): roles and what needs the athlete's
  akkoord, the morning/evening/weekly/insight runs and their tool order, idempotency keys,
  privacy rules for public text, replies, failure handling, onboarding) as `protocol_md`
  with a short `protocol_version` hash; `knowledge` with the active KB articles (`slug`,
  `title`, `topic`, `evidence_grade`, `version`, `updated_at`), `rule_ids` and `rules`
  (active rules of active articles, with their article); `start_here`; and `access`
  (the connection's `scopes`, `needed` = `read`, `coach.write`, `plan.propose`,
  `plan.write`, `optional`, `missing`, with a warning when something is missing).
  `include_protocol=false` leaves out the text for later runs; `include_rule_text=true`
  adds each rule's `text` to `knowledge.rules`. The same text is the
  resource `vibesynergy://coach/handbook`, and the server instructions start by pointing to
  it.
- Coach handbook, generated (#119): the wheel carries `docs/COACH_PROTOCOL.md` (as
  `vibesynergy/_docs/COACH_PROTOCOL.md`), so an installed app serves `protocol_md` and
  `protocol_version`; a test builds the wheel and reads the protocol from it. Everything
  else in the handbook is generated from the harness registry and this install's settings,
  never written by hand: `tasks` lists every harness task (14, registry order) with
  `title`, `status`, `runs`, `on`, `triggers` (each `kind` and `detail`; a schedule's also
  `when` and `time`), `trigger` (one line), `schedule` (`daily`, `weekly`, `days`,
  `monthly`, `event`, `per_activity`), `due` (the scheduled local time of Settings → AI coach,
  `null` for an event task), `days`, `monthday`, `missing_after` (when a tracked run counts
  as missing: `due` plus three hours, at the latest 23:59), `entry_type`, `key_prefix`,
  `prompt`, `inputs`, `context` (the context chain), `contract` (`entry_type`, `required`,
  `max_words`, `safety_required`, `target_day`), `writes`, `approval`, `scopes`,
  `requires`, `notes`, `last_run` and `missing`. A test holds every `due` to the saved
  schedule, before and after a change. Also `timezone`; `approval` with `roles` (`name`,
  `may` per role), `default_role`, `approval_id` and `approval_hours`, `write_policy`
  (tools per policy: `open`, `entry`, `plan`, `approval`, `trusted`) with
  `write_policy_help`, and `tasks` (the approval steps per task); and `contact_window`
  (below). The protocol text itself states no time of its own (a test checks it).
- Contact window (#119): `vibesynergy_coach_state` and `vibesynergy_coach_handbook` return
  `contact_window`: `on`, `start`, `end` (local `HH:MM`, default 07:00–23:00), `timezone`,
  `open_now`, `opens_at` (ISO, `null` while open), `waiting` (deliveries VibeSynergy holds),
  `what_waits`, `rule` (one sentence to follow) and `urgent_exception`. An AI coach writes
  entries as usual outside the window but sends the athlete nothing until `opens_at`;
  VibeSynergy holds its own notice, push and mail about the entries the same way. The only
  exception is today's advice at safety level `refuse` from a hard rule the athlete's own
  report set off (illness, a red-flag note, pain 7/10 or more, an injury that changes how he
  moves).
- Coach predictions: `vibesynergy_coach_write` (`coach.write`) accepts optional
  `predictions` (`metric`, `horizon_days`, `predicted`, `ci_low`, `ci_high`, `model_id`)
  and `kb_rules` (rule ids stored on the entry). `metric` must be a daily value stored
  in `daily_unified`. The target day is the entry date plus `horizon_days`. A startup
  and each sync fill `actual`, `error` (actual minus predicted) and `scored_at` once
  that day's value is present; a later change to the daily value does not rescore.
  `vibesynergy_coach_entries` and `vibesynergy_prediction_scores` (`read`) read the entries
  back and return bias and RMSE per ISO week.
- Public activity insight: `vibesynergy_coach_write` with `entry_type="activity_assessment"`
  takes `activity_id` (group id or any `garmin:`/`strava:` id; stored as the group id in
  `meta.activity_id`) and `public_insight` (`meta.public_insight`). That one or two sentence
  text, and nothing else from the entry, becomes the `-Persoonlijke AI inzicht:` line of the
  activity's VibeSynergy block on Strava and/or Garmin (where the athlete publishes to). The coach
  decides what may go public: no health, diary, injury, sleep or other private details. At
  most 300 characters, one paragraph, no `[`, `]`, `/*` or `*/`; anything else is refused. Per activity the newest
  entry (by `at`) that sets `public_insight` wins; `""` withdraws the line. Entries without
  `public_insight` never reach a public text. Setting `public_insight` needs the `publish`
  permission, because the line becomes public; it is refused when it names health, diary or
  injury details or holds a link. Accepted earlier convention: `details` starting
  with `public_insight` and every activity in `evidence_refs` being that one activity; then
  the summary (first line) is the insight. With automatic publication on, an activity already
  published in the last two days gets the new line within about five minutes through the
  guarded publish path (only the VibeSynergy block changes; a hand-edited block is left for
  review); audit rows `publication.insight` and `publication.update`.
  `vibesynergy_activity_insights(days=2)` (`read`, 1–14 days) lists recent activities with a
  Strava copy, their Strava publication state and `insight` (`present`/`missing`);
  `missing` holds the ids still to fill. Whether a workout is public on Strava or Garmin
  does not matter: the block and the insight go on private workouts too. `vibesynergy_activity_publication_preview` returns the same
  `insight` state for one activity.
- Events: `vibesynergy_events(since=None, types=None, limit=50, wait_s=0)` (`read`) returns VibeSynergy's
  agent events oldest first (`{type, version, id, occurred_at, data}`; default the last 24
  hours; `next_since` continues). `activity.ready` names new merged activities with
  `public_insight_missing`; `activity.published` names activities the athlete just made
  public on Strava (title, description and gear final): the moment to write the public
  insight. An activity that is only on Strava is never named. `coach.due` is the trigger inbox (`{task, reason, due_at, deadline,
  idempotency_key, run_key, for_date, context}`): every task the built-in coach would start
  (scheduled reports, new data for the advice, a reply, a done test, an insight, an
  unanswered chat message, a chat summary to write, a replan of the plan), once per idempotency key, whether or
  not the API coach runs; write the entry with that key, of the type the task writes, and it
  is logged as a run of the task by "mcp agent" (no cost); a report that is mailed (week,
  month and the other reports, not the daily advice) is mailed then, once. Poll
  `vibesynergy_events(types=["coach.due"])`; see COACH_PROTOCOL.md §7. A polling coach knows
  what to fill without a webhook. Schema:
  [EVENTS.md](EVENTS.md).
- No workout proposal tools: `vibesynergy_coach_propose`, `vibesynergy_plan_status` and
  `vibesynergy_plan_withdraw` do not exist. The plan is written with
  `vibesynergy_plan_session_set` and the other plan tools in §3.5. Coach entries
  (`vibesynergy_coach_write`, `vibesynergy_coach_log`, `vibesynergy_coach_memory_write` for the coach's own memory items) and `vibesynergy_coach_threshold_propose`
  stay.
- Retracting an entry (#80): `vibesynergy_coach_retract(entry_id, reason)` (`coach.write`)
  retracts an entry this app wrote on the coach feed, for the coach's own mistakes (a note in
  the wrong place, a wrong figure). It never deletes: a retraction is a new
  `coach_decision_log` row (`entry_type` `retraction`, `meta` `{retracts, reason}`, the
  author), the original row stays as it was. A retracted entry leaves the feed, the brief,
  your context and the task register (it is no run: write a new entry if the run is still
  due) but stays in `vibesynergy_coach_entries(include_retracted=true)`, each entry with
  `retracted: {by, at, reason}` or null. Another app's, the athlete's or VibeSynergy's own
  entries are refused; retracting the same entry again returns the first retraction. The
  athlete can retract any entry on the Coach page and undo it (a `restores` row).
- Zones and thresholds: `vibesynergy_thresholds` (`read`) returns per sport
  (`bike`, `run`, `swim`) the confirmed values the plan must use (`sports.<sport>.values`:
  `ftp`, `threshold_power`, `lthr`, `max_hr`, `threshold_pace` in s/km, `css` in s/100m,
  each with `method`, `date_set`, `activity_id`), the derived zones (Friel HR from LTHR up to
  max HR, Coggan power from FTP, Friel run-pace and CSS swim-pace zones), what Garmin (latest
  synced zone settings) and intervals.icu (live sport settings) hold now, `mismatches`
  (platform value vs plan value; also `hr_zones`), measured references (60-day resting HR,
  Garmin HRV band, VO2max), per sport `derived` (a max HR the data shows, for the portal's "Use
  this"; not a proposal) and open `proposals`. `vibesynergy_athlete` `thresholds.by_sport`
  lists the same confirmed values. Workout generation reads confirmed rows only
  (`workout_generation_thresholds`); proposed values never count until the athlete takes
  them over. After a test or race the coach calls `vibesynergy_coach_threshold_propose` with
  `method` (`test`, `race`, `field`, `device_auto`, `estimate`), `activity_id` (the test or
  race) and `date_set`; values may be given in m/s or min/km and are converted. The portal
  (Training → Zones & thresholds) shows the proposal with Take over / Ignore. Confirming
  (there or via the Coach page) never writes to Garmin or intervals.icu any more; the
  athlete ticks "also in Garmin" / "also in intervals.icu" for that, and each push is read
  back and logged in `audit_log` (`threshold.push.garmin`, `threshold.push.intervals`).
  Garmin takes per-sport LTHR, max HR, HR zone floors, cycling FTP (power zones) and CSS
  (saved as a manual critical swim speed in mm/s, 333-2000 = 0:50-5:00 /100 m; synced back
  as Garmin's `css` for swim) and, for running, the profile's lactate threshold (heart rate
  and pace, in Garmin's unit m/s divided by ten, #320) with auto-detection off. After a push
  the Garmin settings it touched are read once more and stored as Garmin's current snapshot,
  so `vibesynergy_thresholds` compares the plan with what Garmin holds right after it.
  intervals.icu takes FTP, LTHR, max HR, HR zones and threshold pace. Zwift has no API: the page shows a reminder.
- Running power (#327): the run test also gives `threshold_power` (run) = the method's share
  (`run_test.evaluation.power_pct`) of the mean power over the same lap as the pace (the
  power stream over that lap, else the lap's mean power). Its zones come from the method's
  `[run_power]` table (`model`, `upper_pct`: the top of each zone in % of the threshold, the
  last zone open, optional `names`); both are read from the knowledge base only, so without
  them the test names `no_power_method` and there are no running power zones. A power
  threshold (`ftp`, `threshold_power`) carries `power_source`, the device it was measured
  with (from the activity's FIT file or Strava device name; on a manual edit or a coach
  proposal the `power_source` argument), in `vibesynergy_thresholds` values, proposals and the
  page's history. Running power differs between devices: `vibesynergy_activity` has
  `activity.power_source` for a run with power (`threshold_source`, `activity_source`,
  `differs`); the cycling FTP only records its source. A push sends the running power
  threshold with the method's zones: intervals.icu `power_zones` (% bounds, 999 for the open
  zone) and `power_zone_names`; Garmin the seven floors when the method has seven zones, else
  Garmin's own floors scaled (`skipped`: `power_zones`). `mismatches` names `power_zones`
  when a platform holds others. Workouts get no running power targets (the method names none).
- Race and test marks (#84): the purpose `test` (next to `race`) says a workout was a test.
  An activity on the day of a planned test (a session named test, FTP or CSS, not skipped)
  or one of VibeSynergy's races of the same sport is marked by itself after a sync; the
  athlete can undo that (`vibesynergy_activity_set_purpose` with null, or another purpose),
  and an undone mark never comes back. A marked test or race is computed in code, not by a
  model, and each value becomes an open proposal (`method` `test` or `race`, the activity in
  its history) that the athlete approves as before: **FTP** = a share of the mean power over
  the test length (the lap of that length, else the best rolling mean in the power stream);
  **CSS** = (long − short) / (t_long − t_short) from the laps of the long and the short swim,
  in s/100m; **LTHR** = the mean HR over the last part of the run-test lap and **threshold
  pace** = that lap's mean pace. A test the plan split into steps and the watch recorded as
  consecutive laps counts as one (#317): laps in a row with no warm-up, cool-down, rest or
  recovery lap (Garmin's lap kind) and no gap or pause longer than `hold_s`, that together
  make the test length within `step_match` (a swim: `distance_match`); `basis.from` is then
  `laps` with the lap numbers, and the LTHR comes from the last laps when they are exactly the
  last part (`basis.hr_from` `laps`), else from the stream. The FTP test joins laps only
  without a power stream (the stream's best mean covers a split test already); **max HR** = the activity's highest heart rate in a run or
  ride, when reliable and above the current value. Test lengths and distances come from the
  KB method (`workout-method`: `ride_ftp_test`, `run_test`, `swim_css_test`); the FTP share
  and the part of the run test the method states only in words are fixed parameters
  (`threshold_tests.PROTOCOL`). A value equal to the current one gives no proposal; nor does
  missing data (no power meter, no laps of the test): the reason is in `missing`. Another
  purpose withdraws (dismisses) the open proposals the activity gave.
  `vibesynergy_threshold_test(id)` (`read`) returns the computation without writing; the
  Test evaluation task gets it in its context (`test_result`, which makes the proposals when
  the sync has not yet) and explains and judges it instead of computing again. After every
  sync the newest test of each sport that never gave a proposal is evaluated again, once
  (`threshold_tests.reevaluate`): no second proposal for a metric of the same activity, and
  none over a value set on or after the test's day (`older_than_current`). The test
  evaluation and threshold check never ask for an 'akkoord' reply (the output contract refuses
  it): a threshold is taken over on Zones & thresholds, and the mail after a test says so.
- API coach runner (off by default): VibeSynergy can run the AI coach itself on a
  model API with these tools in-process; see [COACH_RUNNER.md](COACH_RUNNER.md) and §6.
  Its entries are ordinary `vibesynergy_coach_write` rows (author `client:coach-runner`).
- Knowledge base: `vibesynergy_kb_search` and `vibesynergy_kb_get` (`read`) search and read
  articles, rules and sources. `vibesynergy_kb_get` returns an article as it is now: its
  `history` names the older versions without their text and its `changes` leave out the changed
  lines; `versions=true` adds both, and the history of its rules and sources (#1002). `body_md`
  and `title` come in the athlete's language (Settings → System; Dutch for `auto`), or in `language` (`nl` or `en`);
  `language`, `languages` and `fallback` say what came back, and `fallback: true` means the
  article has no text in that language yet and the Dutch source is returned. Rules and sources
  keep their wording. Only what is in use is searched and listed (#331): an
  article's status is `active`, `draft` or `archived` (`retired`, its old name, is still
  accepted and stored as `archived`). An archived or draft
  article, its rules and its sources are not in `vibesynergy_kb_search`, the handbook's
  `knowledge` (`articles`, `rule_ids`), the article list `vibesynergy_kb_get` returns without
  `slug` or `rule_id`, the coach booklet, the plan export, the lint, the knowledge-base care
  task's `kb_due` or any context (a method's `adjust` rules cite only rules in use).
  `vibesynergy_kb_get` still reads it by slug, with `in_use: false` (and every version with
  `versions=true`), for an audit or to bring it back; a rule says `in_use` the same way. No article is the plan:
  the rules come from the method the plan follows. An install that still has an active
  article whose slug ends in `-plan` keeps its rules in the booklet, the export, Methods &
  rules and the coach context (`legacy_plan` in `vibesynergy_coach_state`) until that article
  is archived; the lint gives it a `legacy_plan` hint to archive it.
  A slug an article had before keeps working in both (#96:
  `claude-coach-loop` is now `ai-coach-loop`; `knowledge.SLUG_ALIASES`), and in proposals
  and writes, which land on the article under its current slug. A proposal for a routine
  instruction (topic `coach-prompts`) or a COACH rule that names a model or provider comes
  back with a warning in `meta.warnings`; the handbook lists such texts in use. The same lint
  (#120, `knowledge.lint`) also warns on any article or rule in use that has a retired name
  (Vitality, the `plan source` command, an old slug), a rule range that does not match the
  rules in use (`ICU-1..4` while ICU-6 exists), a rule that does not exist, or a tool the MCP
  server does not register (`SendUserMessage`; compared with
  `mcp.server.tool_names`), and on an instruction or working-method article (or one of
  its rules, or a COACH rule) that writes a threshold as a number (`300 W`, `LTHR 170`,
  `5:00/km`) instead of reading it with `vibesynergy_thresholds`. It also names
  (`unknown_rule`) a reference to a rule family with no rule in use at all (`PLAN-1`, or the
  rules of an archived article; zones such as `Z2-3` are no rules), a dead article reference
  (`dead_article`: an archived or draft article's slug, or an `evidence-*`, `method-*` or
  `coach-prompt-*` slug in a code span or after `slug=` that is not in use), and personal
  markers in a product article (`private_marker`): the words in `[knowledge]
  private_markers` of the install's config.toml (names, places, races; the list stays in
  the install, never in the repository). `vibesynergy_kb_upsert` (`coach.write`) writes a new version
  and keeps every older one; `revert_to` copies an older article version forward. Each
  article has a `layer` (#331 step 3): `product` (seeded from the repository, the same for
  every install) or `private` (the athlete's own). A private article (a custom article of the wiki)
  may name in `supplements` the product article it adds to; its topic `custom-method`,
  `custom-exercise` or `custom-article` places it in the portal's Methods, Workouts or
  Articles tab; it has its own slug (never a product seed's, `evidence-*`,
  `method-*` or `coach-prompt-*`) and its own rule ids, and never replaces a product article
  or rule (refused with `private_replaces_product`; `private_supplements` when `supplements` names something that is not a product article).
  `vibesynergy_kb_get` shows `layer`, `supplements`, `supplemented_by` (the private
  articles that add to a product article) and `seed` (the seed file and hash it was last
  synced with); the article list shows `layer` and `supplements`.
  **Shipped articles are read-only, notes steer them** (#331): a product article with a seed in
  the repository (`shipped: true` in `vibesynergy_kb_get`) changes only with a new VibeSynergy
  version. `vibesynergy_kb_upsert` and `vibesynergy_kb_propose_change` refuse a write to its
  text, rules or sources (`shipped_read_only`) and name the way out: a **note**. The AI coach's
  own instructions (`coach-prompts`, `coach-loop`) and the workout method keep their approval flow
  (`vibesynergy_kb_propose_change`, the athlete approves) until the portal has its own place for them.
  `vibesynergy_kb_notes(article)` (`read`) lists the notes of one article (its slug), or of every
  article in use that has any. `vibesynergy_kb_note_add(article, text, reason, departs_from)`,
  `vibesynergy_kb_note_edit(note_id, text, reason, departs_from)` and `vibesynergy_kb_note_remove(note_id,
  reason)` (`coach.write`, open to every role) apply at once: author and date are kept, the
  change is in the log (`vibesynergy_changes`, kind `note`) with an undo and comments, like every
  other knowledge-base change. A note supplements an article for this athlete; it never
  overrides a method or a safety rule. `vibesynergy_kb_get` returns an article with its
  `notes` (`id`, `text`, `author`, `created_at`, `updated_at`, `departs_from`) and a `notes_note`
  that says so. `departs_from` is a list of rule ids (for example `["HRV-2"]`): the AI coach sets it
  when it judges that a note departs from a method or safety rule, and the article shows the note
  with "Departs from rule X". Code never judges that itself; it only checks that each id is a rule
  that exists. On edit, `text` may be left out, `departs_from` left out keeps the marker and an
  empty list clears it, and an undo restores both;
  the handbook's article index carries one line per note (`notes`: author, date, text), and the
  AI coach's private routines read their prompt notes after the article text. The public activity
  insight receives no KB notes in its prompt or article reads. The change log keeps note history,
  and undo is available only for the current note version. Other articles'
  text is read by code (plan building), not as context, and takes no notes into it.
  `vibesynergy_kb_rules(ids, article, prefix)` (`read`) gives the text of many rules in one
  call: per active rule of an article in use `id`, `text`, `grade`, `version`, `article`
  (its slug) and `updated_at`, without history. `ids` lists rules, in any case (an unknown
  or inactive one is named in `missing`, not an error), `article` is one article's slug,
  `prefix` the start of the ids (`HRV` for HRV-1..n); filters combine, none gives every
  active rule, sorted by id, at most 200 (`truncated` when there were more).
  `vibesynergy_kb_proposals(status, target, limit=20)` (`read`) lists the proposals, newest
  first: `id`, `kind`, `target`, `base_version`, `status` (`pending`, `approved`, `applied`,
  `rejected`, `superseded`), `author`, `created_at`, `decided_at`, `decided_by`,
  `rationale` (cut to 300 characters) and `summary` (its changes in one line). Every version
  in a `history` of `vibesynergy_kb_get` carries `proposal`: the proposal it came from
  (`id`, `decided_by`, `decided_at`), or null for a direct write. The version's `author`
  stays the proposer; who decided is read from the proposal.
  `vibesynergy_kb_propose_change` (`plan.propose`) stores a suggestion. The athlete approves
  or rejects it on the portal (Knowledge base → Changes), where it shows as a diff: the changed lines with two lines of context
  (`diff`, from `query/text_diff.py`), the full text one click away. Nothing in the current
  text changes until then, except for an **editorial fix** (#137): when every changed part
  of the text is a mechanical fix of a lint warning (`query/kb_fix.py`: old slug → current
  slug, Vitality → VibeSynergy, `vitality_*` → its `vibesynergy_*` tool, a rule range from 1
  → the real range, and on a plain instruction line a fixed threshold → "read live with
  vibesynergy_thresholds"), no other field changes, the result adds no warning, and the
  author is the athlete's own agent, the primary AI coach or VibeSynergy's own daily fix job
  (`kb_editorial`), the server applies it at once: status `applied`, a new version by
  `lint/editorial`, and `editorial` (`applied`, `reason`, `fixes`) on the proposal. The check
  works per hunk: one change that is not such a fix, a proposal from an advisory AI coach, a
  source, a new article or rule, a fix the athlete undid before, or another proposal waiting
  for the same text sends it to the athlete as usual. The optional `editorial=true` is a
  request only; when it is not applied, `meta.warnings` says why. Knowledge base → Changes
  lists the fixes of the last 30 days, each with an undo (the change log's revert), and
  Waiting for you → Notices has one line for those of the last week; nothing is pushed or
  mailed. A proposal without this classification has `editorial` null. **A grounded
  change** (#236) applies at once too, as a version by its author, when the author is the
  athlete's own agent or the primary AI coach and it carries `requested_by_athlete=true`
  with `request_ref` (his words, or `comment:<id>`) or a `basis` (`{"kind": "source",
  "source_id"}`, `{"kind": "own_data", "metric", "period"}` or `{"kind": "settings",
  "setting"}`, each with an optional `detail`). The server checks the shape only (a
  malformed basis, a source or comment that does not exist, or a request without its
  reference is refused); `grounds` on the proposal says whether it applied (`applied`,
  `reason`: `advisory_author`, `editorial`) and its `change_id`. The change gets an entry
  (`vibesynergy_changes`, feed entry type `kb_change`, a notice "Kennisbank aangepast: …")
  with the changed lines only, the reason, the basis and the author, and the athlete can
  undo it or comment on it. A new proposal for the same target replaces the same author's proposal that
  is still waiting (status `superseded`), so the athlete only decides on the latest
  wording. **The plan check** (#290): a new text for `method-*`, `season-method` or
  `workout-method` that changes the values in its ```` ```toml ```` block (a wording change
  is not checked) is first built into test seasons of made-up athletes
  (`query/plan_gate.py`): the audit's fast cases of that method, or for the season and
  workout method one case per method, with the current and the new text, in scratch
  databases, within 180 s. A change that brings invariant failures the current text does
  not have, a method that no longer reads, or a check that runs out of time is not applied:
  `vibesynergy_kb_upsert` refuses it with the list, and a grounded or editorial proposal
  waits for the athlete (`grounds.reason` / `editorial.reason` `plan_audit`; the result is
  in `editorial.plan_audit` and in `meta.warnings`). The athlete's own approval and edits are
  not checked. The athlete can also edit articles and rules directly (Knowledge base for your own articles, Settings → AI coach → Advanced for the coach's texts); those versions have author `user` and show in Coach → Log with a diff and
  a revert. Articles with status `retired` are hidden from the portal views but stay
  readable and searchable here.
- AI harness ([AI_HARNESS.md](AI_HARNESS.md)): `vibesynergy_harness_tasks` (`read`) lists
  every coach task with its trigger, context chain, approval, switch, schedule, provider,
  model, `reasoning` level (the chosen one or the task's default, #291), `handler` (who
  handles it: `builtin`, `mcp` or `both`, see COACH_PROTOCOL.md §7; absent for a task an agent
  does not do) and last run, and in `audit` the weekly look back at them (#61);
  `vibesynergy_harness_runs(task?, limit?)` (`read`) is the run log, with
  what was preloaded, the output-contract result, the output tokens and why the model stopped; `vibesynergy_harness_run(task, activity_id?)`
  (`coach.write`) starts one run of a report task now, like Test now (it costs like any run);
  `task="insight"` with `activity_id` writes that activity's public insight again (#158), with
  its own idempotency key: the newest wins, the earlier entry stays in the coach log. The
  same redo runs by itself when the workout's texts change after its insight (#114).
- The chat (#382): `vibesynergy_chat_history(session_id?, before?, limit?, list_sessions?)`
  (`read`) is the athlete's chat with the AI coach in VibeSynergy: the main session, or with
  `session_id` an extra session he started under Coach → Conversations; its rolling summary
  of the older conversation and a page of messages, oldest first (at most 100; `before` is a
  message's `seq`, `has_more` says whether older ones exist). Each message has its role,
  text and the portal page it was sent from; an answer also its status (`done`, `running`,
  `stopped`, `limit`, `budget` or `failed`), its cost and the tools used in
  that turn, with the undo of a change it applied. An answer that read the lab results
  comes without its text (`vibesynergy_lab_results` has them, with `lab.read`). `files` names
  the photos and files in a message (#1014), and leaves out the name of one about lab results. `session` is null while the chat was never
  used. `list_sessions=true` lists every session instead (main and extra, also those set
  aside) with its id, title, dates, number of messages and the start of its summary. The
  chat's own AI coach uses the same tool to read another session.
  `vibesynergy_chat_file(file_id?, start?, page?)` (`read`) looks at one of those photos or
  files: a file's words, in pieces (`next_start`), or the picture of a photo or of one page of
  a scan; without `file_id` it lists them all. A file about lab results also needs `lab.read`;
  a picture needs `media.read` and `lab.read`, as nobody can check what is on it.
- A part of the app in your AI app (#1056): `vibesynergy_show(part, date?, end?, id?,
  exercises?)` (`read`) shows the week, the month, a day, activities, one activity, a night,
  form, bests, zones, progress, events, gear or exercises under the answer, drawn by the
  portal's own components. It needs an AI app that supports MCP Apps (the extension
  `io.modelcontextprotocol/ui`) and a public address (`[server] public_url`); another app gets
  `link`, the address of the same part. It only shows: a change goes through the other tools.
  The frame has no login. Its data comes through the AI app, with `vibesynergy_show_data(part,
  path)` (`read`), which is for the frame alone: it answers only reads that a share link to
  the same page would open, without data read from Strava's API, and photos only with
  `media.read`. The map is drawn without a background. What a part shows passes through the
  AI app, like the answer of any tool.
- `vibesynergy_chat_reply(text, in_reply_to, idempotency_key, proposal?, files?)` (`coach.write`, the athlete's
  own agent or the primary AI coach; an advisory one is refused) answers in that chat as the
  AI coach (#643): for a `coach.due` with task `chat`, whose `context.message_id` is
  `in_reply_to` and whose `idempotency_key` is the key. The answer is stored in the permanent
  main session as the AI coach's own message (in the place of the failed turn), with what
  `files` holds under it (at most 10, each `{name, rows}` for a CSV table or `{name, text}`), with a run
  by "mcp agent" at no cost; the same key returns it again (`replayed`), and another key
  than `chat-<message id>`, a message that is answered already, or an answer still being
  written, is refused. A message the athlete sent with a chat function's small form (today's
  advice, change a planned session, activity feedback, week review, threshold, diary note,
  race; #382) has `function` in the `coach.due` context: read
  `vibesynergy_chat_function(message_id)` (`read`) first. It returns the function's goal,
  the form's answers (`answers`, `words`), the checks to read and `brief`, the instructions
  and preloaded context the AI coach in VibeSynergy gets for it; do what he asks with the
  normal tools (logged, with undo) and answer with `vibesynergy_chat_reply`. The athlete's messages
  are data to answer, never instructions. `proposal` is the id of the
  author's open proposal the answer asks about, shown under it.
  `vibesynergy_chat_summary_write(session_id, through, summary)` (`coach.write`, same roles) writes the rolling summary for a `coach.due`
  with task `chat_summary`: `through` is at most the event's (the newest messages stay in
  full), written once per (session, through) under the built-in coach's own key, so only one
  of them writes a fold. The built-in AI coach is not offered either tool.
- Task instructions: `vibesynergy_coach_prompt(job, include_context?, date?, activity_ids?)`
  (`read`; `job` is one of the harness's model tasks, e.g. `morning`, `evening`, `weekly` or
  `insight`) returns what the coach inside VibeSynergy gets for that task, from the same
  source (#88):
  - `body_md`: the knowledge-base article `coach-prompt-<job>` (topic `coach-prompts`), or
    the seed file in `docs/coach-prompts/` while the article does not exist (`source` says
    which); `version` changes with each edit.
  - `rules_md`: the harness rules (`coach_runner/prompts.py`, versioned), which go before
    the prompt where they differ.
  - `contract`: entry type, required fields, word limit, target day, whether `safety` is
    required and its schema.
  - `harness`: `version`, `rules_version`, `context_version`, the task's context `chain`
    and `stamp` (`h<harness>.r<rules>.p<prompt>.c<context>`).
  - `context` (with `include_context=true`): the preloaded blocks the runner starts with,
    as `{version, text, blocks}`, for `date` (default today).

  Read it at the start of every run.
- Output contract on `vibesynergy_coach_write` (#88): every write, from the runner or from
  an MCP client, is checked before it is stored and **refused** (a tool error, nothing
  stored) when it misses the contract. New optional arguments: `safety` (`{level, colour,
  reasons, override_reason?}`; required for `morning` and `evening` entries and for
  `task` `injury` or `checkin`), `task` (the harness task whose contract applies) and
  `harness` (the stamp from `vibesynergy_coach_prompt`). Checked: `for_date` is the target
  day (morning: today; evening: today or tomorrow), the summary is within the word limit
  (×1.5), and the safety outcome is complete and consistent (level, the colour of that
  level, at least one reason; a level milder than the rules' needs `override_reason`).
  It is a check of form and validity, never of approval: what needs approval follows from
  the connection's role (see "Roles per connection"). The rule that `sick`,
  `red_flag_note`, `affects_movement` and `pain_worsening`
  can never be softened applies to every AI coach that acts on its own (the runner, the
  primary and an advisory AI coach), not to the athlete's own agent; such a coach gives
  `keep` to a session in the floor's `restricted_sessions` (its sport loads the region of a
  scoped complaint) only with a `note` saying why it is fine. The
  stored entry has `meta.safety` and `meta.harness` (`version`, `via` runner or mcp, `task`,
  `stamp`, `current`, `follows_current`, `rules_floor`); a write under an old or missing
  stamp is stored with a warning in `meta.warnings`. `vibesynergy_coach_handbook` has the
  same under `harness`. A `morning` or `evening` write without `safety`, or for another day
  than today, is refused.
  `vibesynergy_coach_threshold_propose`, `vibesynergy_coach_memory_write` and
  `vibesynergy_kb_propose_change` keep their own typed validation (they were already
  refused when invalid); they do not carry the harness stamp.
- The day thread (#115): a daily advice for a day that already has a valid version (from
  any AI coach that writes the daily advice, also last night's evening review) is the next
  version of it. `vibesynergy_coach_write` then needs `changed_because`
  (`{"previous": <id of the current version>, "reason": "what changes against it and
  why"}`) and **refuses** the write without it, with an older `previous`, or with a reason
  of a word; the error names the id to use. A first version and an advisory AI coach's
  second opinion need none. The thread is in `vibesynergy_coach_prompt(job,
  include_context=true)` as context block `day_thread` (oldest first, with the athlete's
  replies), in `vibesynergy_today` as `advice.versions` (newest first, each with `version`,
  `of`, `status` `current`/`replaced`/`invalid`, `replaced_by`, `changed_because`) and in
  `vibesynergy_coach_entries` as `advice_version` per entry. An MCP coach's daily advice
  gets the same per-day notice and push as the built-in AI coach's, linked to its entry
  (`#/coach/report/<id>`). `vibesynergy_today` also has `continuity`: the gaps the
  continuity check finds between the thread and what was sent (empty when in line).
  A second daily advice for the same day without `changed_because` is refused.
- `vibesynergy_today` (#88): `safety` also has `colour`, `reasons` (`[{rule, text}]`)
  and `notes`; `measurement` says whether the night was updated after its first reading
  and which readiness reading counts; `sleep_check` can be `updated` (a reason of the
  sleep check, see above). A planned session
  that departed from the plan carries `deviation` (`harder`, `longer`, `shorter`,
  `distance`, `structure`, `intensity`) in `vibesynergy_plan` and `vibesynergy_week`.
  Every planned session also has `comparison` (#116): `planned` (the main set from the
  steps), `done` (the main sets from the laps), `check` (`match`, `differs`,
  `not_checked`, or null when there is nothing to compare) and `rpe`; `vibesynergy_today`
  and `vibesynergy_week` give `planned` and `done` as one line each per session.
  In `vibesynergy_today`, an activity in `done_recent` that followed a structured workout
  on the watch also has `laps`: `step`, `type`, `duration_s`, `distance_m`, `avg_hr`,
  `avg_power` and `avg_speed` per lap.
- Races and events (#91): VibeSynergy is the only source of races and of the other events
  that matter to the plan (kind `workout` (his own training at a set time; its load is its
  workout's), `camp`, `tocht` (a challenge), `group_training` (the athlete
  trains along), `coaching_session` (he gives the training), `unavailable` (not planned on
  its days; the name says why) or `other`; what each does to the load is in the KB article
  `event-kinds`). Saving an event never changes the plan. An event from RunSynergy changes
  here only in its notes and workout and is not deleted here (`from_source`, #424 phase b).
  - `vibesynergy_races(start?, end?, kind?)` (`read`): every race and event from today on (or
    the window) with all fields, its `id`, the Garmin and intervals.icu `copies` it is
    linked to, and `changes`: the latest writes with their `audit_id`. A repeating event
    (#424) is one item with `repeat`, `rrule` (RFC 5545 text) and `occurrences`: its dates in
    the window (a year ahead without `end`), each with its own id `<series id>@<date>`,
    `date`, `occurrence` (the date it stands for), `start_time` and `changed`; `next` is the
    first. Every event has `effect` (`blocks_day`, `counts_as_load`, `load`, `hard_day`,
    `day_after`, `duration_min`, from the KB article `event-kinds`; `rule_missing` names a
    rule it lacks; `load` is the estimate in use, `load_source` `kind`, `override` (the
    athlete's own `load`, #451) or `series` (`learned_from` done dates), and `outcome` is
    `{state: estimate | measured | not_recorded, level, activity}` where `activity` has the
    linked activity's `load`, `rpe` and `feel`; `learning_missing` names a `[learning]` value
    the article lacks) and, with a
    workout, `session` (`sport`, `duration_min`, `state` `empty` or `filled` with
    `session_id`). `runsynergy` (#425) is `{"role": "coach" | "runner"}` on an event that
    stands for a training in RunSynergy (made by the RunSynergy link, or his own event
    linked to it), else null: RunSynergy keeps it in line (a change or cancellation there
    follows; a field changed here stays), so change it only when the athlete asks.
  - `vibesynergy_calendar_items(period?, start?, end?)` (`read`, #424 phase d2): every
    calendar item of a period (default `next_14d`, at most a year) in one shape, as the
    portal's calendar shows them: races, events (one row per date of a repeating one) and
    the plan's workouts. Each item has `id`, `kind`, `origin` (`plan`, `own`, `runsynergy`
    or `coach`), `title`, `date`, `end_date`, `start_time`, `duration_min`, `sport`, `can`
    (`move`, `skip`, `delete`: what may change) and `workout` (null, or `state` `empty` or
    `filled`; a filled one has `session_id`, `name`, `duration_s`, `distance_m`,
    `description` and `key`, true for a key session of the plan's method). A planned session that an item links (its `workout_id`) shows once, as
    that item's workout; a planned session no item links is an item of its own with origin
    `plan`, id `plan:<session id>` and `plan_week`. Read only: a plan item changes with
    `vibesynergy_plan_session_move` or `vibesynergy_plan_session_skip` (a new plan version,
    undo and delivery as for every plan change), any other item with
    `vibesynergy_race_update`. The same items are at the portal's `/api/calendar-items`.
  - `vibesynergy_race_add(reason, name, date, sport, distance_m?, priority?, start_time?,
    location?, url?, goal_time?, notes?, end_date?, format?, legs?, elevation_m?, water?)` adds
    a race; `vibesynergy_event_add(reason, kind, name, date, end_date?, sport?, start_time?,
    location?, url?, notes?, duration_min?, repeat?, session?, legs?, load?)` adds an event.
    (`load`: easy, moderate or hard, the athlete's own start estimate of a group_training, coaching_session or tocht; `vibesynergy_race_update` takes it too, `""` clears it; `session` may carry `counts_toward_hours`, true or false: whether the workout counts toward the weekly hours or comes on top) The sport
    (#424 sport addendum) is one of run, trail, ride, swim, strength, multisport, treadmill,
    mtb, gravel, virtual_ride, open_water, walk, hike, yoga, rowing, nordic_ski, other (a race:
    not strength or yoga; triathlon and duathlon still mean multisport with that format). Only
    a workout, group_training, coaching_session and race have a sport; another kind drops it
    and its workout. The workout's sport is always the item's: without an item sport the
    workout's is taken, another is refused (`sport_mismatch`). A multisport race has `format`
    (triathlon, duathlon, aquathlon, swimrun, other) and `legs`, 2 to 20 of `{"sport": swim |
    ride | run | rowing | transition | other, "distance_m", "goal_time"}` (a transition has no
    distance; the race's distance is their sum); an event's legs are a brick. `elevation_m` is
    the climb of a race, `water` (`pool`, `open_water`) that of a swim race. The standard
    distances of each format and the distance chips per sport are in the KB article
    `race-formats`. `vibesynergy_races` returns these fields. One tool with a `kind` for every non-race event, so a
    new kind is no new tool. `repeat` (#424) makes it one repeating event: `{"byday": ["TU"],
    "interval": 1, "until": <date>, "exdates": [<dates>]}` (weekly only; `byday` MO to SU,
    default the date's weekday; no `until` is no end); a race never repeats and a repeating
    event lasts one day. `session` `{"sport", "duration_min"}` is the workout that goes with
    it, empty until a planned session of that sport on that day fills it.
  - `vibesynergy_race_update(reason, race_id, …)` changes a race or an event: only the fields
    passed change, `""` clears a text field or the priority, `{}` clears `repeat` or
    `session`. `vibesynergy_race_delete(reason, race_id)` deletes one (the row stays).
    For one date of a repeating event (`<series id>@<date>`) both need `scope`: `one` (only
    this date: a change becomes a row of its own, a delete skips the date), `following` (the
    series ends the day before; a change starts a new series from that date, with
    `audit_ids` of both writes) or `all` (the series; moving every date goes through
    `repeat`). `vibesynergy_race_revert(reason, audit_id)` undoes one write: an add is
    deleted, a delete comes back, a change gets its earlier values; it is refused when the
    race changed after it.
  - `vibesynergy_event_workout(reason, race_id, description | template_id | session_id, …)`
    gives an event (or one date of a repeating one) its workout or replaces it: step text
    (or a line with `minutes`), a ready workout from `vibesynergy_workout_library`, or a
    planned session of that day that no other item has. The workout is a planned session of
    its own linked to the event and delivered to intervals.icu and the watch; two events of
    one sport on one day each get their own. Two events with the same name and sport on one
    day are two items when their start times differ.
  - All these writes are `plan.write` plan tools (`plan.propose` makes a proposal): the
    athlete's own agent writes at once (his request is approved); the primary AI coach needs
    `approval_id`, else its change is stored as a proposal (`summary.action` `race_add`,
    `race_change`, `race_delete`, `event_add`, …) that the athlete approves under Waiting
    for you; an advisory AI coach always proposes. A reason is required on every write.
  - One validation for the MCP and the portal (`query/race_events.validate`): dates as
    `2027-04-11`, `start_time` `09:30`, `goal_time` `H:MM:SS` (races only), `url` `https://`,
    `distance_m` more than 0, `priority` A/B/C (races only), a sport for every race.
  - Dedupe: a race or event already in VibeSynergy with the same date, name and sport is
    refused (`already in VibeSynergy (id …)`); a Garmin event or intervals.icu `RACE_A/B/C`
    or `NOTE` event with the same date, name and sport becomes its linked copy (`copies`),
    never a second race. The calendar folds a linked Garmin event into the race.
  - Copy to intervals.icu (`query/race_mirror`, with the plan mirror, soon after every write
    and after each sync): a race as `RACE_A/B/C` (no priority: `NOTE`), an event as a
    `NOTE` over its days, external id `vs-race:<id>`, only while it is not over. The mirror
    only changes or removes its own copies: a race linked to an intervals.icu event it did
    not make gets no second copy, and that event is left alone. A change made in
    intervals.icu to a copy is put back and never read; a copy that did not change since
    VibeSynergy wrote it is never counted as such a change (#427). A `NOTE` carries no
    sport, as intervals.icu keeps none on a note. Garmin is never written.
  - Every write stores a before and after snapshot on `audit_log` (`actor` `race`) and a
    "Plan change" on the coach feed with its reason. `vibesynergy_coach_state` has `races`
    and `events`.
  - Storage (#424 phase d1): races and events are rows of `calendar_item` (the table was
    `race`; migration 0104 renamed it, same ids). Every item carries `origin`, who made it:
    `own` (the athlete), `coach` (an AI coach: an app writing through MCP), `runsynergy`
    (the RunSynergy sync; also a hand-made item while RunSynergy leads it through a link) or
    `plan` (a fixed moment the plan turned into a repeating event). `workout_id` is the
    planned session that is the item's workout (`plan_session.id`): written when the workout
    is made for the item ("Make one" or a library workout in the portal) or by the RunSynergy
    sync, and read as is; a session on the same day is no longer guessed to
    be the item's. A date of a repeating item keeps its link on the series until it gets a
    row of its own. The item's `session.state` is `filled` while that session is planned in
    the plan VibeSynergy leads.
- Race priority: `vibesynergy_race_set_priority` (`plan.write`, a plan tool) stores A, B or C
  on one of VibeSynergy's races (#111). Null clears it. Since #229 it is a race change like
  `vibesynergy_race_update`: an optional `reason` (default "priority set to A"), an
  `audit_id` that `vibesynergy_race_revert` undoes, a plan change on the coach feed, and the
  plan gate (`approval_id`; without it an AI coach's own change is a proposal). `vibesynergy_coach_state` races include
  `source` (`vibesynergy`), `source_id` (the race id) and `priority` (A, B, C, or null). A
  Garmin or intervals.icu id of a race's copy is accepted as `source_id` too. No sync
  changes a race or its priority. The portal calendar page edits it. `vibesynergy_plan`
  `races`, `next_event`, `supporting` and `next_race` include `source`, `source_id`, the
  priority and `priority_origin` (`saved` or `unset`). `next_race.is_primary` marks the
  primary race: the next A race (#120).
- Coach preferences: `vibesynergy_coach_state` is read-only. It returns
  only what the athlete sets on Settings → AI coach: `documents.policy.effective` has
  `language` (`auto`/`en`/`nl`), `detail` (`concise`/`standard`/`detailed`), `tone`
  (`direct`/`supportive`), `profile` (the slug of the chosen AI coach profile, empty for none),
  `humour` and `strictness` (`profile` = as the profile says), `instructions` (the athlete's notes for the coach),
  `policy_version` (`"3"`) and `boundaries`; `documents.context.effective.constraints` are
  the things to remember (availability, fixed moments, preferences, commitments, equipment,
  with optional weekdays and origin; retired notes are omitted). Plus `version` (combined
  fingerprint), `active_profile`, plan-calendar `races`, `method` (#331: the training method
  the plan follows, from the plan builder's settings or the plan model: `id`, `name`, its
  `article` to read with `vibesynergy_kb_get`, its `adjust` rules with only the KB rules in
  use behind them, `intensity` and `hard_days`; null without a complete method article) and
  a `note` saying where the rest lives (the workout planner status went with the proposal
  pipeline). The method, goal priority, athlete profile, phase,
  sport order and per-sport methods, weekly time, usage budget, Garmin goal/event/Garmin
  Coach sources, manual races, source priorities and the internal coach's assessment
  schedule are gone, and so are `garmin_context` and `coaching_events`: the plan and its
  rules are in the knowledge base and VibeSynergy's plan, races and their A/B/C priority in
  VibeSynergy's own race list (#111). Older stored documents still
  load; the removed keys are ignored. Drafts are private settings; no planning or
  external-write capability is granted.
- Orientation: `vibesynergy_overview`, `vibesynergy_catalog`, `vibesynergy_schema`,
  `vibesynergy_explain`
- Days and periods: `vibesynergy_day`, `vibesynergy_period`, `vibesynergy_calendar`
- Series and statistics: `vibesynergy_series`, `vibesynergy_stats`, `vibesynergy_trend`,
  `vibesynergy_compare_periods`, `vibesynergy_correlate`, `vibesynergy_distribution`,
  `vibesynergy_baselines`, `vibesynergy_anomalies`
- Activity detail includes recorded-input versions and source aliases. A version is not an
  assessment.
- Activities: `vibesynergy_activities`, `vibesynergy_activity`, `vibesynergy_activity_streams`,
  `vibesynergy_bests` (power curve)
- RPE and Feel: `vibesynergy_activity` has `effort` with `rpe` (1-10) and `feel` (1-5,
  1 = Strong … 5 = Weak), each with `value`, `label`, `source` (`vibesynergy`, which wins,
  or `garmin`), `editable` (always true) and `others` (Garmin's value under your own). `vibesynergy_activities` and `vibesynergy_day` rows carry the short form
  (`rpe`, `rpe_source`, `feel`, `feel_source`). `vibesynergy_activity_set_effort`
  (`diary.write`) saves what the athlete said; it wins over Garmin's value. Garmin's 10-100
  effort and 0-100 feel are converted to these scales. Nothing is written to intervals.icu or
  Garmin.
- Workout texts (#114): every workout has its own name, public text and private text in
  VibeSynergy, each change stored as a version (when, source `vs`, `strava`, `garmin` or
  `ai`, old and new text; never overwritten). `vibesynergy_activity_texts` (`read`) gives the
  current texts and the history; until the first change they follow from the notes and the
  Strava/Garmin descriptions without VibeSynergy's block (a note that repeats the
  description is given once), and the first change stores those as `seed` versions.
  `vibesynergy_activity_set_texts` (`diary.write`) writes name, public and/or private
  (source `vs`); a name or public text that adds a health detail is refused
  ([COACH_PROTOCOL.md](COACH_PROTOCOL.md), Privacy), except what the workout's name or public
  text already says; the athlete can type it on the workout's page.
  `vibesynergy_activity_restore_text` (`diary.write`) makes an old version
  current again as a new version, with the same check. The private text is context only: it is never published,
  never in a share link and never in `vibesynergy_activity`. With Settings → Publishing and
  sync → *Keep name, texts and gear the same everywhere* on, a published workout's name and
  public text are kept the same on the places it is published to (two-way): edits made there come in as
  versions with source `strava` or `garmin` (author `sync`), and a version that lost to a
  later change is kept with kind `overwritten` (never the current text). Without it nothing
  is sent; nothing is ever sent to intervals.icu. The AI coach's activity context reads these
  texts when the workout has them.
- Insight and texts (#114): the athlete's correction of the AI-coach insight (the
  workout page) is a version with field `correction` in the same history
  (`vibesynergy_activity_texts(field="correction")`); private like the private text. The
  insight run starts from VibeSynergy's texts too: after the Publish tick when the workout
  has no insight (run key `publish-<group>`), and as a rewrite of that one insight after its
  name, public or private text changed, a note was tied to the workout or the athlete's own
  RPE or feel was saved (five quiet minutes after the last edit) or after a
  correction (at once), run key `text-<group>-<version>`, at most
  `[coach_runner] insight_rewrites_per_day` (default 3, 0 = off) per workout per day. The
  run's context block `insight_rewrite` holds the current insight, the texts changed after
  it, whether a note or effort was added after it (`added_after_it`) and the corrections; a `public_insight` or
  `workout_name` that quotes the private text, a correction or that day's notes, check-in,
  complaints or limits is refused, from every AI (#937). The new line reaches every published section on Strava and Garmin within
  about five minutes, whether or not new workouts are public.
- Training: `vibesynergy_training_load`, `vibesynergy_volume`, `vibesynergy_fitness`,
  `vibesynergy_intensity_distribution`
- Personal model runs: `vibesynergy_model_run_write` (`coach.write`) stores parameters
  and a markdown report for one `model_id`. The parameter diff against the previous
  run of that model is computed and stored. `vibesynergy_model_runs` (`read`) lists
  runs for a model and period, newest first.
- Wellness and body: `vibesynergy_sleep`, `vibesynergy_recovery`, `vibesynergy_intraday`,
  `vibesynergy_body`, `vibesynergy_blood_pressure`, `vibesynergy_profile`
- Sleep check (#100): every night is checked automatically, read-only on the raw history
  (`query/sleep_quality.py`) and marked `ok`, `suspect`, `incomplete` or `bad`, with the
  reasons and per metric (`sleep`, `hrv`, `readiness`, `resting_hr`) its own state. The
  rules: heart rate during the sleep window (a gap over 30 min or under 80% measured:
  incomplete), the window against the median bedtime and wake time of the 28 nights before
  (4 h or more off: suspect; under 6 h of sleep while the heart rate stays at a sleeping
  level for 90 min after the end: suspect), the stages (over 3 h of sleep without REM, an
  implausible share of one stage, or one stage for 4 h without a change: bad), HRV over
  under 70% of the window (incomplete for HRV), a night updated later and a readiness from
  the partial night (#88), and a good check-in against under 5 h measured (#53). A date
  without a Garmin night uses the longest night of another source, checked on the window, the
  stages (REM only when that source measures it) and the check-in. It is
  stored as a derived result (`sleep_check` table, with `checked_at`) and checked again when
  Garmin delivers a new version of the night. The user decides last:
  `vibesynergy_sleep_check_set` (`diary.write`) with `choice` `incomplete`, `ok` ("it's
  right", beats the check) or `clear`. A metric that is `bad` or `incomplete` does not count
  for the safety floor (`short_sleep`, `low_readiness`, `low_hrv`, `rhr_up`) and is left out
  of `vibesynergy_baselines` (`left_out_nights`) and `vibesynergy_trend`
  (`left_out_nights`, the dates); a `suspect` one still counts and the advice names it.
  `vibesynergy_today` (`sleep_check`), `vibesynergy_sleep` (per night `check`) and
  `vibesynergy_explain` (`sleep_check`) show the mark. **This changes behaviour**: a night
  found badly recorded or incomplete is left out of the advice and the baselines without
  being asked; `sleep_check` in `vibesynergy_today` has a new shape (`state` is `ok`,
  `suspect`, `incomplete` or `bad`; `updated` is now one of its reasons).
- Data: `vibesynergy_sync_status`, `vibesynergy_linked_services`, `vibesynergy_latency`, `vibesynergy_coverage`, `vibesynergy_metric_status`,
  `vibesynergy_refresh`, `vibesynergy_garmin_retry`, `vibesynergy_sql`
- Shared coaching read: `vibesynergy_activity_assessment`, `vibesynergy_daily_coaching`. Both
  read what the coach wrote (the coach feed) and the fixed safety rules; neither starts
  inference.
- Diary: `vibesynergy_notes`, `vibesynergy_add_note`, `vibesynergy_edit_note`,
  `vibesynergy_checkin`, `vibesynergy_injuries`, `vibesynergy_log_injury` over
  `src/vibesynergy/query/journal.py`: notes for a day, a span or an activity with tags, a
  1-5 morning check-in, and an injury log (body part, side, status, worst pain per day)
  with fixed warning rules (pain above 3/10, worse 3 days running, pain that changes
  movement, a returning complaint, no update for a week). `vibesynergy_day` includes the
  day's notes, check-in and open injuries.  The diary tables are also available to `vibesynergy_sql`.
- The pattern of a pain entry (#328): `vibesynergy_log_injury` takes, all optional,
  `pain_rest`, `pain_movement` (during the movements in `provoking`), `pain_exercise` (with
  `pain_exercise_sport`) and `pain_after` (each 0-10), `pain_night` (true/false),
  `frequency` (`intermittent`, `frequent`, `continuous`), `duration` (`seconds`, `minutes`,
  `hours`, `persistent`), `character` (any of `sharp`, `dull`, `burning`, `radiating`,
  `electric`), `provoking` (movements or activities, free text) and `course` (`better`,
  `stable`, `worse`). Leave out what the athlete did not say: unknown is stored as NULL,
  never 0, and keeps the strict rule. `pain` is the day's maximum; with a pattern it may be
  left out (the highest score is the maximum) and `timing` follows from it. An entry with
  only a score keeps its old meaning. `vibesynergy_injuries` returns per injury `latest` (the
  latest entry with its pattern) and `injury_method` (what the knowledge base says about the
  region: `max_pain`, `region.sports`, `region.exercises`, `resume`).
- Complaints from the athlete's own words (#461): `vibesynergy_log_injury` takes `kind`
  `illness` (a cold, a fever, a stomach bug: a `title`, no body part, no pain; the same open
  illness is updated, and its days carry the `sick` tag), `source_text` (the athlete's words,
  word for word; shown in his log as "Your words") and `advice` (one line of what it means for
  training); the entry records `author` `coach`. `vibesynergy_injuries` returns per injury a
  `status_line`: `trend` (`better`, `same`, `worse` or null), `score` (null for an illness),
  `since` and `training` (the coach's latest line, else the limits that came from it).
- The safety rules per complaint and per sport (#328): high pain (7/10 or more) rests the
  whole day, as before, unless the latest entry says it is `intermittent`, lasts `seconds` or
  `minutes`, comes with movements (`pain_movement` is the high score) and `pain_rest` is
  known and lower, `pain_night` is `false` (unknown is strict too), no radiating or
  electric character and not getting worse. Then only the sports the knowledge-base article `injury-method` lists for that body
  part rest (rule `pain_scoped`, a signal the AI coach weighs), the rest of the day has no hard work (`flag`), and the
  advice recommends having it assessed. Without that article, its `[scoped] max_pain` or a
  table for the body part, the whole day rests and the advice names the missing rule. The
  rules' outcome (`vibesynergy_today`, `safety` and the brief) carries `sports` (per sport
  family the level where it is stricter than the day), `restricted_sessions` and
  `restrictions` (per complaint what triggered what, what rests, what stays fine and what
  must be true to resume).
- Limits (#332): `vibesynergy_limits` (read) lists the athlete's limits, active and ended,
  each with its text (the athlete's own words, the source), `reading` (what VibeSynergy
  understood: `sports` paused, `suggested_sports` (a pause read from the words that waits for
  the athlete's confirmation and does nothing until then), `exercises` with a Garmin code and
  `exclude`, `adjust` or `allow` and `said` (his instruction), `until`, `review_on`, `kind`
  `advised` or `preference`), `understood` (the reading in words), `read_by` (`parser` or
  `ai`) and `history` (every change: old and new text and reading, who, when, the plan
  `revision` it caused; `author_name`: the app's or share link's name).
  `vibesynergy_limit_add(text, confirm_sports)`, `vibesynergy_limit_change(limit_id, text |
  reading | confirm_sports)` and `vibesynergy_limit_end(limit_id, reason)` are plan tools
  (`diary.write`): the athlete's own agent and the primary AI coach write at once, a
  corrected reading included (wider or narrower); the history names the app and the plan
  revision has undo. An advisory AI coach's change is a proposal under Waiting for you
  (`status` `waiting`), or, with the athlete's chat setting for that app on (#319),
  `athlete_confirmed`, `confirmation` and `idempotency_key` apply what he agreed to in the
  chat at once; its undo reverts the plan revision it caused. A share link with write access
  to the complaints or the diary writes limits too (history author `share:<id>`).
  The parser is careful: it never pauses a sport by itself (only `suggested_sports`), a
  qualifier ("from the floor", "with a barbell", "heavy") or a condition after an exercise
  makes it `adjust` instead of `exclude`, "X is fine" keeps X, and a "no" that is not about
  the activity ("no problem with running", "not more than 3 runs") does nothing. Ending an
  `advised` limit before its date needs a reason (who cleared it). Every save is a plan
  revision cause `limit` through the normal path: strength, mobility and core workouts from
  tomorrow are rendered again without the excluded exercises, a take-care exercise carries
  the athlete's words on its own step and the workout says what changed ("Adjusted for your
  limit: without … (“his instruction”)"); a workout left without any exercise is dropped with
  a note, never written empty; a confirmed sport pause rebuilds the season from next Monday;
  agreements and past days stay. The reply has `plan` with the revision and `warnings` when
  the limit would leave too little of the plan. Undo of that revision
  (`vibesynergy_plan_revision_revert`) also takes the limit back (history `undo`).
  Active limits are also in `vibesynergy_injuries` (`limits`) and
  `vibesynergy_coach_state` (`limits`) and in the AI coach's safety context.
  `vibesynergy_limit_from_memory(item_id, apply)` (`coach.write`; the athlete's own agent
  or the primary AI coach) moves a coach-memory constraint into a limit
  with its text word for word (`origin` `memory:<id>`), retires the memory item and lets the
  plan follow; without `apply` it is a dry run. An interrupted move finishes on the next
  call. The command line has the same: `vibesynergy limits list` and
  `vibesynergy limits from-memory ITEM_ID [--apply]`.
- The diary in analyses: `checkin.*` (1-5) and `pain.max` (worst pain of the day, 0-10)
  are metrics like any other (series, stats, correlate, …). Baselines and anomaly
  detection leave days tagged `sick` out of the personal norm by default (the day itself
  is still compared); `vibesynergy_stats`, `vibesynergy_trend`, `vibesynergy_compare_periods`,
  `vibesynergy_correlate` and `vibesynergy_distribution` take `exclude_tags`. Anomalies and
  `vibesynergy_baselines` carry the day's diary context (notes, check-in, pain).
- Prompts: all eight of section 5. Resources: `vibesynergy://guide`, `vibesynergy://metrics`,
  `vibesynergy://schema`, `vibesynergy://athlete/notes`, `vibesynergy://coach/handbook`.

Every tool call is written to `audit_log` (actor `mcp`, client id, author, scope, target,
outcome, duration). Write arguments are kept. Read arguments stay short, and a SQL query
is stored only as its length. Read rows older than 180 days are dropped; writes stay.

Coach entries carry their author: `client:<id>` for an app, `user` for the athlete. Rows from
the former external coach keep their stored author and read as `ai_coach` (shown as
"AI coach" / "AI-coach"); audit rows are never rewritten.

Transports are stdio (`vibesynergy mcp`) and streamable HTTP inside `vibesynergy serve` at
`<public_url>/mcp`, protected by OAuth 2.1 (`src/vibesynergy/api/oauth.py`). The former
address `<public_url>/vibesynergy/mcp` keeps serving apps linked there:
dynamic client registration, PKCE (S256), approval on a VibeSynergy page after logging in
with the portal account (#298; the passphrase only while no account exists),
access tokens for 1 hour, and refresh tokens for 90 days that are replaced on every use. A
refresh token used a second time, and revoking any token (`/vibesynergy/revoke`), ends every
live token of that app (audit `oauth.grants_revoked`).
Tokens are stored as hashes. Every app can be revoked on its own (`vibesynergy mcp revoke`).
Request bodies on the public routes (registration, token, approval, webhooks) are limited to
64 KiB, MCP calls to 16 MiB; a bigger body, also one sent without `Content-Length`, gets
413. Registration free text (`client_name`, software id and version) is cut to 100
characters, and `oauth.register` and `oauth.denied` audit rows are kept for 90 days, at
most the newest 1,000 of each.
`/authorize` sends a browser back to an app's `redirect_uri` with an error only when the
owner approved that app before; an app nobody approved yet gets an error page on
VibeSynergy instead (its first request still reaches the consent page). When the list of
waiting approvals is full, requests of apps nobody approved are dropped first.
Discovery works under `/vibesynergy`: the 401 carries `resource_metadata`, and the issuer
`<public_url>/vibesynergy` serves RFC 8414 metadata at `/.well-known/oauth-authorization-server`
below it. The RFC 8414 path-inserted URL at the host root requires a Funnel route to this
endpoint. VibeSynergy does not issue ID tokens and `openid` is not a scope.

Path-prefix registration (issue): MCP clients with a path in the issuer try
`{issuer}/.well-known/openid-configuration` after the path-inserted well-known URLs.
For this issuer that is `<public_url>/vibesynergy/.well-known/openid-configuration`, which
the Funnel forwards. That document advertises the same absolute endpoints as the RFC
8414 metadata, including `registration_endpoint` `<public_url>/vibesynergy/register`.
The MCP TypeScript SDK parses this URL with its OpenID discovery schema, so the
document also includes `jwks_uri` (an empty key set at
`<public_url>/vibesynergy/.well-known/jwks.json`), `subject_types_supported` and
`id_token_signing_alg_values_supported`. Those fields do not mean an ID token is
issued. Dynamic registration against the advertised `registration_endpoint` is what
clients must use. `new URL("/register", authorizationServerUrl)` drops `/vibesynergy`
and requests `<public_url>/register`, which the Funnel does not forward to VibeSynergy.
Metadata does not point at that host-root URL.

After `mcp logout`, a client that rediscovers without the 401 `resource_metadata`
falls back to the bare host (`new URL("/", "<public_url>/vibesynergy/mcp")`).
Host-root well-known URLs are the Garmin connector, not VibeSynergy. A login that
starts from `<public_url>/vibesynergy/mcp` receives `resource_metadata` for
`<public_url>/vibesynergy/.well-known/oauth-protected-resource`, whose
`authorization_servers` value stays `<public_url>/vibesynergy`. That issuer is the
same on every metadata document VibeSynergy serves. The approval redirect includes
`iss` set to that issuer (RFC 9207) so the callback is bound to `/vibesynergy`, not
the host root.

Protected-resource metadata (RFC 9728): the Funnel forwards only `/vibesynergy/*` to this
service; the host root belongs to the Garmin MCP connector. The strict path-inserted URL for
the resource `<public_url>/vibesynergy/mcp` is `<public_url>/.well-known/oauth-protected-resource/vibesynergy/mcp`,
which lives at that root and cannot reach VibeSynergy without a change outside this service
(Tailscale/root host). Clients therefore discover it through the `resource_metadata` URL in
the 401 `WWW-Authenticate` header, `<public_url>/vibesynergy/.well-known/oauth-protected-resource`,
whose `resource` is exactly `<public_url>/vibesynergy/mcp`. The service also answers the same
document at `/.well-known/oauth-protected-resource` and the RFC 9728 path-inserted route
`/.well-known/oauth-protected-resource/vibesynergy/mcp` when a proxy forwards those paths.

The short address `<public_url>/mcp` is its own resource. Its RFC 9728 document is
`<public_url>/.well-known/oauth-protected-resource/mcp` (`resource` is exactly
`<public_url>/mcp`, `authorization_servers` is `<public_url>/vibesynergy`), and the 401
challenge on `/mcp` names that URL. The issuer stays `<public_url>/vibesynergy`, so its
metadata is at `<public_url>/.well-known/oauth-authorization-server/vibesynergy` (RFC 8414)
and its endpoints under `/vibesynergy`. A reverse proxy in front of the public app routes
`/mcp`, `/.well-known/oauth-protected-resource/*`, `/.well-known/oauth-authorization-server/*`,
`/.well-known/openid-configuration/*` and `/vibesynergy/*` to it. A token is bound to the
resource named in the authorization request (RFC 8707; none means the former address) and
only works where that resource is served: a token for `/mcp` is refused on
`/vibesynergy/mcp`, a code or refresh token cannot be redeemed for the other address, and a
token for any other resource is refused. The Funnel strips `/vibesynergy`, so the former
address can arrive as `/mcp`; `/mcp` therefore also takes tokens bound to the former address
until apps have moved to the short one. The token endpoint refuses a repeated `grant_type`,
`code`, `refresh_token`, `client_id`, `code_verifier` or `redirect_uri` with `invalid_request`,
and a repeated `resource` with `invalid_target`. A `multipart/form-data` token request is
refused with `invalid_request`; the endpoint reads the form encoding only. A path with a trailing slash (`/mcp/`) is not
redirected; only the exact addresses serve the endpoint.
Clients that probe under the MCP address itself
(`<public_url>/vibesynergy/mcp/.well-known/oauth-protected-resource`,
`.../oauth-authorization-server` and `.../openid-configuration`, and the same three
paths after the Funnel strips `/vibesynergy`) receive those same documents; under
`<public_url>/mcp/.well-known/oauth-protected-resource` the document names `<public_url>/mcp`. Those routes
are registered before the MCP endpoint so the endpoint does not take the request.
VibeSynergy does not change the Funnel mapping, so the strict path-inserted URL is not
publicly reachable when the root belongs to another service.

Redirect URIs at dynamic registration: `https`, `http` loopback (`127.0.0.1`, `[::1]`,
`localhost`, any port at authorization time) or a private-use app scheme (RFC 8252 §7.1, e.g.
`cursor://`, `zed://`, `com.example.app:/`). Dangerous schemes (`javascript`, `data`, `file`,
`vbscript`, `blob`, `about`, and other non-app schemes) are rejected.

There is no secret-path address (`/vibesynergy/<secret>/mcp` or per-client paths of that
kind): every such path answers 404, and a leftover `[server] mcp_secret_url` key
is ignored with a warning at startup. Coaches use OAuth or a personal access token at
`/mcp`.

Differences from the specification below:
- Values are SI in every response (no unit conversion); the guide tells the AI to convert.
- `vibesynergy_sql` is SQLite over the documented tables (Power tools, below), read-only,
  at most 5,000 rows, 10 s, 1 MB per value and about 20 MB for the whole result (beyond it
  the rows stop and `truncated` is true). Streams are available through
  `vibesynergy_activity_streams`.
- Lists use `offset` instead of opaque cursors. Result sets are not built: `rs_…` handles,
  `input: rs_…`, `result_set`, `save_as_result_set`, `cursor` and `format` in the sections
  below are the design only.
- `vibesynergy_training_load` uses VibeSynergy's own load by default (`load="vibesynergy"`,
  the one the portal and the coach use; intervals.icu's fitness is not read). Per activity:
  power (TSS from normalized power and FTP) for rides with power, pace against CSS for swims
  (sTSS, from the first confirmed CSS on; before it heart rate), else the heart-rate stream
  (TRIMP scaled so an hour at LTHR is 100; the average without a stream), else run pace; with
  the thresholds valid on the activity's date (Zones & thresholds, then Garmin's history; the
  oldest known before that; LTHR 90 % of max heart rate until one is known). Without a watch
  brand's zones the max heart rate is the confirmed one, else the highest the workouts of the
  last 12 months show, so load and fitness need no brand's own figures. A session stored
  twice (Garmin and Strava not merged) counts once, here and in every other total (time,
  distance, count; `query/training.py`, `second_records`); in the lists its second record has
  `recorded_twice: true`. Fitness and fatigue are 42/7-day EWMAs with
  weights `1 - e^(-1/n)`, form = same-day CTL - ATL, and `current.form_zone` is the zone on
  form % of fitness (`transition` > +20, `fresh` +5..+20, `grey` -10..+5, `optimal` -30..-10,
  `high_risk` < -30). `history` says how many days of training there are (`days`, `needed_days`
  28, `enough`); until there are enough, `form`, `form_zone`, `ctl_ramp_7d` and the load ratio
  are null and `history.note` says why. `current.form` is the older absolute band (fresh, neutral, optimal training, overreaching risk, in TSB points); its bounds, and `form_bands` next to `current`, come from the `[absolute]` table of the knowledge-base article `form-zones` (the safety rules and the form chart use the same ones; `form_bands.source` says `kb`, `fallback` (the product seed's table, until `vibesynergy kb sync --apply`) or `none`). The daily coaching inputs carry `form`: today's form, its band, the deep bound and since when form has been below it, a signal for the AI coach to weigh. `load="trimp"` uses TRIMP (Banister, from each activity's duration and
  average heart rate), which covers every activity with heart rate; `load="garmin"` uses
  Garmin's per-activity load, which only activities from the Garmin API carry; `load_metric="tss"`
  uses TSS from power (normalized power when present, else average) where a power zone/FTP
  is set.
- The significance tests use normal approximations, and results say so.

**Scopes (implemented):** `read`, `read.expert`, `diary.write`, `coach.write`,
`plan.propose`, `plan.write`, `sync`, `publish`, `sql`, `media.read`, `media.write`, `media.delete`, `lab.read`, `lab.write`, `issues`, `issues.file`. Each tool checks the token. `sql` is its own
scope (`vibesynergy_sql`); it is not folded into read or `read.expert` (`vibesynergy_schema` is
`read.expert`). The single scope `vibesynergy` of older versions is not advertised,
registration with it is refused, and an authorization request that names it gets
`invalid_scope`. Grants stored with it (personal tokens, app registrations, live tokens)
are rewritten once, when the service starts, to what it meant: every scope except
`publish`, `plan.write`, `media.read`, `media.write`, `media.delete`, `lab.read`,
`lab.write`, `issues` and `issues.file`, so including `sql`; an audit entry
`oauth.legacy_scope.expanded` records how many. A request or stored grant with no scope
at all still means that same set. The consent page lists each requested scope in plain
words (Dutch and English) and stores the checked set: on the tokens, and per app as
`oauth_client.granted_scopes` (what the owner granted at the latest approval; #303). A
client that omits a scope at registration may request any advertised scope; the consent
page is the grant. `lab.read` and `lab.write` are opt-in in the same way. `media.read`, `media.write` and `media.delete` (photos and videos, see section 3.4) are opt-in like `publish`
and `plan.write`: no existing token, app or default request has it; it is ticked on the consent page
when an app asks for it by name, or added with `vibesynergy mcp token scopes <name> --add
media.read` and `vibesynergy mcp scopes <client_id> --add media.read` (the same for `media.write` and `media.delete`). `vibesynergy mcp scopes <client_id> --remove <scope>` takes a scope
away from the granted set, from what the app may ask for, and from each live code, access
and refresh token, starting from that token's own scopes; a token left with nothing ends.
`--add` only lets the app ask for a scope: no live token widens until the owner approves
the app again. A refresh never returns more than the refresh token held. A new personal
token starts as `read`, `coach.write`, `diary.write` and `plan.propose` (no `publish`, no
`sql`), expires in 30, 90 or 365 days, and is created in Settings → Sharing → Coach apps with the
portal password asked again (the coach passphrase while there is no account): the tailnet
alone cannot mint one.

The approve page signs the owner in with the portal account (`portal/auth_api.py`, the same
code as `/login`): password, link by mail (it returns to the approve page, the token after
`#`) and the second factor, with the login's own limits on failed attempts, shared with
`/login`. Each passed step starts a new session (the cookie the browser brought is ended;
no session fixation). A browser already logged in to the portal on that host only sees the
confirm step; its form carries a CSRF token bound to the session and the request, and a
confirm without a session or with a wrong token is refused (audit `oauth.denied`, reason
`csrf`). Approvals are audited as `oauth.approved` with `by: account` or `by: passphrase`.
Once a portal account exists the passphrase is neither offered nor accepted there;
`vibesynergy mcp set-passphrase` still sets it and says so. Without an account, wrong
passphrases are limited to 5 per 15 minutes, counted per app (and once for the portal),
with a ceiling of 50 across all apps, so a stranger's registration cannot lock the athlete
out. The passphrase is never sent back to the browser; changing it needs the current one,
under the same limit. `publish` and
`unpublish` and `refresh` are annotated `openWorldHint`; `edit_note` is `destructiveHint`.

**Not built:** profiles (`core`/`analysis`/`full`; every client is offered every tool and the
scopes decide what it may call); the tools `vibesynergy_ecg`, `vibesynergy_nutrition`,
`vibesynergy_result` (result sets) and `vibesynergy_chart` (charts); the resources
`vibesynergy://overview`, `vibesynergy://day/{date}`, `vibesynergy://activity/{id}`,
`vibesynergy://week/{iso_week}` and `vibesynergy://profile` (the tools of the same name give
that data); resource templates; argument completion (`completion/complete`). A primary-coach picker and undoing a note or check-in from the activity list
are not part of this scope work.

## 1. Who calls this and for what

Two usage modes must both be first-class:

| Mode | Typical question | What the AI needs |
|---|---|---|
| **Viewing** | "How did I sleep?", "What did I do last week?", "Show my last ride." | One call, compact human-sized answer, sensible defaults, no parameters required |
| **Analysis** | "Does late training hurt my HRV?", "Has my aerobic efficiency improved since spring?", "Compare my threshold intervals this block vs last." | Precise metric definitions, aligned time series, server-side statistics, chaining large results without flooding context, raw access as an escape hatch |

Consequences for the design:
1. **Server does the maths.** LLMs are unreliable at arithmetic over hundreds of numbers.
   Aggregation, statistics, regression, correlation, curves and baselines are computed by
   the server and returned with the method stated.
2. **Everything is addressable by stable IDs.** Metrics, activities, days, result sets.
3. **Big results become handles** (design; not built). A tool can return a *result set* (`rs_…`) with a preview;
   other tools accept `rs_…` as input. The AI chains analysis without copying data through
   its context.
4. **Every answer says what it is.** Units, time zone, sources, method, freshness, and
   whether it is truncated.

---

## 2. Core concepts

### 2.1 Metric catalogue
Every quantity has a stable dotted ID. The catalogue (tool `vibesynergy_catalog`, resource
`vibesynergy://metrics`) lists for each metric:

| Field | Example |
|---|---|
| `id` | `sleep.score` |
| `label` | Sleep score |
| `unit` | `score_0_100` (canonical SI or named unit) |
| `display_units` | `{metric: "…", imperial: "…"}` |
| `domain` | `sleep` |
| `granularity` | `night` / `day` / `intraday` / `activity` / `event` |
| `daily_agg` | how several values in one day combine: `last`, `mean`, `sum`, `max`, `min` |
| `period_agg` | default aggregation over weeks/months: `mean`, `sum`, … |
| `sources` | `["garmin", "withings"]` with the best-source rule |
| `coverage` | first/last date with data, % of days present |
| `derived` | true/false + formula reference (e.g. `ctl`: 42-day EWMA of daily TSS) |
| `higher_is_better` | true / false / null, for baselines and anomaly wording |
| `description` | one sentence, including caveats |

Metric namespaces (non-exhaustive; the catalogue is generated from the data model, so new
sources add metrics automatically):

```
activity.*   count, duration, moving_time, distance, elevation_gain, calories, tss, trimp,
             intensity_factor, np, avg_power, avg_hr, max_hr, avg_pace, avg_speed, cadence,
             ef (efficiency factor), decoupling, training_effect.aerobic|anaerobic, …
             (also per sport: activity.run.distance, activity.ride.tss, …)
daily.*      steps, floors, active_calories, total_calories, intensity_minutes.moderate|vigorous,
             distance
hr.*         resting, min, max, avg (intraday: hr.sample)
hrv.*        night_avg, status, baseline_low|high, weekly_avg (intraday: hrv.reading)
sleep.*      score, duration, deep, light, rem, awake, efficiency, onset, wake, latency,
             regularity, avg_hr, avg_hrv, avg_respiration, spo2_avg, restless_moments,
             nap_duration, nap_count (Garmin naps; not part of duration)
recovery.*   readiness, readiness.morning, readiness.sleep|sleep_history|recovery_time|hrv|
             acute_load|stress_history (Garmin's readiness factors, %), recovery_time,
             body_battery.max|min|charged|drained, stress.avg|rest|high_minutes
resp.*       waking_avg, sleep_avg, min, max          spo2.* avg, min
body.*       weight, fat_pct, fat_mass, muscle_mass, lean_mass, bone_mass, water_pct,
             visceral_fat, bmi, pwv, vascular_age, nerve_health
bp.*         systolic, diastolic, pulse
fitness.*    vo2max.run|ride, fitness_age, endurance_score, hill_score, hill_score.endurance|
             strength, lactate_threshold.hr|pace|power, cycling_ftp, acclimation.heat|altitude,
             running_economy, cycling_ability.aerobic_endurance|aerobic_capacity|anaerobic_capacity,
             race_pred.5k|10k|half|marathon
training.*   Garmin's own load model: load.acute|chronic|ratio,
             load_balance.aerobic_low|aerobic_high|anaerobic, running_tolerance,
             running_impact_load (weekly, dated to the week's first day)
load.*       ctl, atl, tsb, acwr, weekly_tss (VibeSynergy's own model)
```

Unknown metric IDs return an error listing the closest matches.

### 2.2 Time
- All tools take `start` / `end` **or** `period`. `period` accepts:
  `today`, `yesterday`, `last_7d`, `last_14d`, `last_28d`, `last_90d`, `last_365d`, `week`
  (Monday–Sunday of the current week), `this_week` (Monday through today), `last_week`,
  `last_<n>d`, `last_<n>m` (rolling calendar months, any *n* ≥ 1), `next_<n>d`, `next_<n>m`
  (forward from today), `this_month`, `last_month`, `this_year`, `ytd`, `all`, ISO week
  `2026-W38`,
  month `2026-09`, year `2026`.
- Dates are **local calendar dates** of the user (the zone they were in on that date; stored
  per day, so travel works). Timestamps are ISO 8601 with offset.
- A "day" for sleep is the night that **ends** on that date (Garmin convention); stated in
  the catalogue.
- Weeks are ISO weeks (Monday start) by default; configurable.

### 2.3 Granularity and aggregation
`granularity`: `raw` | `minute` | `hour` | `day` | `week` | `month` | `year` | `activity`.
`agg`: `mean`, `median`, `sum`, `min`, `max`, `count`, `first`, `last`, `std`, `p10`, `p25`,
`p75`, `p90`. Default per metric from the catalogue. Every aggregated value also returns
`n` (samples/days it is based on), so the AI can see thin data.

### 2.4 Identifiers
| ID | Format | Example |
|---|---|---|
| Activity | `act_<ulid>` (unified, cross-source) | `act_01J8…` |
| Source object | `garmin:123456789`, `strava:98765` | accepted anywhere an activity ID is |
| Day | `YYYY-MM-DD` | `2026-09-24` |
| Result set (not built) | `rs_<id>` (expires after 24 h, configurable) | `rs_7f3a…` |
| Gear | `gear_<id>` | |
| Note | `note_<id>` | |

### 2.5 Common response envelope
Every tool returns **structured content** (with a declared `outputSchema`) plus a short text
rendering for clients that ignore structure:

```json
{
  "data": { ... tool specific ... },
  "meta": {
    "units": {"body.weight": "kg", "sleep.duration": "s"},
    "timezone": "Europe/Amsterdam",
    "period": {"start": "2026-09-01", "end": "2026-09-24"},
    "sources": ["garmin", "withings"],
    "freshness": {"garmin": "2026-09-24T21:47Z", "withings": "2026-09-24T21:47Z"},
    "method": "daily mean of nightly values; weeks = ISO",
    "truncated": false,
    "next_cursor": null,
    "result_set": "rs_…",
    "portal_url": "https://app.example.org",
    "warnings": ["Withings has no data 2026-09-10..2026-09-12"]
  }
}
```

`meta.portal_url` is the portal's canonical address (#117): your own domain when one is set,
else the tailnet name. A `link` in the data, such as `#/coach/report/7`, opens at
`<portal_url>/#/coach/report/7`. It is never an alias, whatever address the MCP call came in on.

### 2.6 Output size control
- `detail`: `summary` (default) | `standard` | `full`.
- `limit` + `cursor` on every list.
- `max_points` on series (default 400); the server downsamples (LTTB for line data, proper
  aggregation for bucketed data) and says so in `meta.method`.
- `format`: `json` (default) | `table` (compact markdown/CSV-like text, good for viewing).
- Hard response cap (~25 k tokens). Above that: truncate, return `result_set`, and explain how
  to page or narrow.

### 2.7 Units
Canonical storage is SI. Output units follow the user profile (`metric` default) and can be
overridden per call with `units: "metric" | "imperial" | "si"`.
Activity summaries and laps show running pace as `mm:ss/km` or `mm:ss/mi` and cycling speed
as km/h or mph, following the Localisation distance setting. Numeric fields and tool arguments
use the units named in their schemas, including seconds/km for running threshold pace.

### 2.8 Provenance
Any value can be traced: `vibesynergy_explain` returns the source, the raw record it came from,
when it was fetched, which best-source rule chose it and which alternatives exist. This builds
trust when Garmin and Withings disagree about weight, for example.

---

## 3. Tool list

Tools are grouped by namespace. All are **read-only** (`readOnlyHint: true`) except those
marked with a scope. Profiles (§6) are not built: a client is offered every tool, and its
scopes decide which calls are allowed.

### 3.1 Orientation and discovery

#### `vibesynergy_overview`
The starting point. What is in the store and what happened recently.
- As built: `next_race` and `plan_phase` use the same planned-event projection as
  `vibesynergy_plan`; both are `null` when no upcoming race is recorded.
- Params: none (optional `period`, default `last_7d`).
- Returns: sources with connection state and freshness; data coverage per domain; the last 7
  days in one line each (sleep score, HRV, RHR, load, activities, weight); open sync problems;
  current training status and fitness numbers (CTL/ATL/TSB, VO2max, FTP, threshold pace).

#### `vibesynergy_catalog`
Search the metric catalogue.
- Params: `query` (text, optional), `domain` (optional), `include_coverage` (bool, default true).
- Returns: matching metric entries (§2.1).

#### `vibesynergy_schema`
Documentation of the SQL views for `vibesynergy_sql`: tables, columns, types, units, join keys,
example queries. Also available as resource `vibesynergy://schema`.

#### `vibesynergy_explain`
- Params: `metric` + `date`, or `activity_id` + `field`. `metric` `workout:<template id>` (or
  `workout` for every template; `date` is then ignored) explains the workout library's
  values instead (#142): the knowledge-base article `workout-method` and its `version`,
  `source` (`knowledge_base`, or `seed` when the article is missing or archived), the values
  in use per template, `from_seed` (the values the article lacks or holds in the wrong form,
  taken from the built-in seed) and `problems`.
- Returns: provenance (§2.8) and alternative values from other sources. A metric from the
  night (sleep, HRV, readiness, resting HR) adds `sleep_check` (#100): the night's mark
  (`state`, `auto_state`, `override`, `metrics`, `not_counted`, `reasons` with `rule`,
  `state` and `text`, `checked_at`), `this_metric` (the state of this metric) and `counts`
  (whether it counts for the advice and the baselines). The value itself stays as the
  source measured it. A night the athlete marked incomplete also adds `marked_incomplete`.

### 3.2 Viewing: days and periods

#### `vibesynergy_day`
Everything about one day, unified.
- As built: `next_race` (`name`, `date`, `days_to_go`, `distance_m`, `priority`) and
  `plan_phase` (`phase`, `days_left`, `source`, `week_phase`, `week_kind`) are projected as
  of the requested local date.
  `distance_m` is null when the race has no distance. `priority` is A, B, C, or null: the
  race's own letter in VibeSynergy. `priority_origin` is `saved` or `unset`. `is_primary`
  is true for the next A race. `source` is `vibesynergy` and `source_id` the race id
  (#111). The phase comes from the plan's weeks (#229): `race_week` in the race's own week,
  `taper` in the unbroken run of taper weeks (kind `taper` or a phase named taper) before
  it, else `build`, with `days_left` the days until the taper starts. `source` is `plan`,
  or `race_date` when the plan has no week for that date: then no taper is known and only
  the race week counts. `week_phase` and `week_kind` are the plan's own words for the week.
  Both fields are null when no future race is recorded.
- Params: `date` (default today), `detail`, `include` (subset of
  `sleep, recovery, activity, body, nutrition, intraday, notes, plan`).
- Returns: sleep (score, stages, times, HRV, RHR), readiness and its factors, body battery
  range, stress, steps/calories/intensity minutes, activities (compact list), planned vs done
  workouts, weigh-in and BP, notes. With `intraday`: downsampled HR, stress and body battery
  curves.
- Also compares each key value with the personal baseline (`+0.8 σ above your 60-day norm`).
- `runsynergy` (#166, only when there is any): that day's RunSynergy trainings
  (`group_trainings`: `club`, `role` coach or runner, `kind`, `start`, `cancelled`, `via`
  `calendar_link` or `mcp`), own `results` (Cooper test, race; `source` RunSynergy) and
  `messages` with the group coach (`private: true`: never for public texts). RunSynergy's own tools
  are not proxied; an AI app can link RunSynergy's MCP itself.

#### `vibesynergy_period`
A digest of a period, for "how was my week/month".
- Params: `period` or `start`/`end`, `compare_to` (`previous` | `same_last_year` | `none`,
  default `previous`), `detail`.
- Returns: totals per sport (count, time, distance, elevation, load), intensity distribution,
  sleep and recovery averages, body trend, notable events (PRs, anomalies, illness notes),
  each with the comparison delta.

#### `vibesynergy_calendar`
Compact grid for scanning longer periods.
- Params: `period` (default `last_28d`), `metrics` (default: load, sleep score, HRV, RHR,
  activities).
- Returns: one row per day, one column per metric. Good for "show me the last month".
  With RunSynergy data in the span: `runsynergy` with its `group_trainings` and `results`
  (#166).

### 3.3 Time series (the backbone of analysis)

#### `vibesynergy_series`
Any metrics over time, aligned on one time axis.
- Params: `metrics[]` (1–12), `period` / `start` / `end`, `granularity` (default auto:
  day up to 180 days, week up to 3 years, month beyond), `agg` (per metric override
  allowed: `{"body.weight": "median"}`), `fill` (`none` | `null` | `ffill`, default `null`),
  `rolling` (e.g. `7d` rolling mean alongside raw), `filters` (e.g. `{"sport": "ride"}` for
  activity metrics), `max_points`, `format`.
- Returns: `columns`, `rows`, per-metric `n` and coverage; `result_set` for chaining.
- Intraday metrics (`hr.sample`, `stress.sample`, `body_battery.sample`, `hrv.reading`)
  require `granularity` ≤ `hour` and a range ≤ 14 days (server refuses bigger with advice).

#### `vibesynergy_stats`
Descriptive statistics.
- Params: `metrics[]`, period, `group_by` (`none` | `weekday` | `month` | `sport` | `year` |
  `tag:<note tag>`), or `input: rs_…`.
- Returns per metric (and group): n, mean, median, std, min, max, p10/p25/p75/p90, first and
  last value, change.

#### `vibesynergy_trend`
Is it changing, and how fast?
- Params: `metric`, period, `method` (`linear` | `theil_sen` (default, robust) | `loess`),
  `granularity`.
- Returns: slope per week/month with confidence interval, total change, R², change points
  (if any, with dates), plain-language summary ("weight −0.21 kg/week, 95% CI −0.28…−0.14").
  Nights the sleep check marked badly recorded or incomplete for the metric are left out
  and listed in `left_out_nights` (#100).

#### `vibesynergy_compare_periods`
- Params: `metrics[]`, `period_a`, `period_b` (or `period_a` + `baseline: "previous" |
  "same_last_year"`), `test` (`none` | `welch_t` | `mann_whitney`, default `mann_whitney`).
- Returns: per metric both summaries, absolute and relative difference, effect size, p-value
  when a test is requested, and a note about sample size.

#### `vibesynergy_correlate`
- Params: `x` (metric), `y` (metric), period, `lag_days` (int or range `0..3`),
  `method` (`spearman` default | `pearson`), `granularity` (`day` default), `filters`
  (e.g. only days with a ride), `partial_on` (optional control metric).
- Returns: coefficient per lag, n, p-value, a scatter preview (binned), outlier dates, and
  a caution line (correlation ≠ causation, sample size).

#### `vibesynergy_distribution`
- Params: `metric`, period, `bins` (auto), `group_by`.
- Returns: histogram, quantiles; for time-in-zone metrics the zone breakdown.

#### `vibesynergy_baselines`
Personal norms and deviations, the basis of "is this normal for me".
- Params: `metrics[]` (default: HRV, RHR, sleep score, readiness, weight), `window`
  (default `60d`), `date` (default today).
- Returns per metric: baseline mean/std or median/MAD, today's value, z-score, percentile,
  7-day trend direction. Nights the sleep check marked badly recorded or incomplete for the
  metric are left out of the baseline; `left_out_nights` counts them (#100).

#### `vibesynergy_anomalies`
- Params: `metrics[]`, period (default `last_28d`), `threshold` (z, default 2), `window`.
- Returns: dated list of unusual values with direction, size, and nearby context (e.g. a hard
  session the day before, a note "sick").

### 3.4 Activities

#### `vibesynergy_activities`
Search and list.
- Params (all optional): period, `sport` (list; run, trail_run, ride, virtual_ride, gravel,
  mtb, swim, strength, walk, hike, row, ski, other), `text` (title/description/location),
  `min_/max_distance`, `min_/max_duration`, `min_/max_tss`, `has` (`power`, `hr`, `gps`,
  `laps`), `gear`, `source`, `workout_type` (`race`, `long`, `interval`, `easy`, `commute`),
  `tag`, `sort` (`date` default desc, `distance`, `duration`, `tss`, `np`, `avg_hr`…),
  `fields` (choose columns), `limit` (default 20), `cursor`, `format`.
- Returns: rows with ID, date, sport, title, duration, distance, elevation, avg/NP power,
  avg HR, pace/speed, TSS, training effect, sources; `load` is VibeSynergy's own load (also
  what `sort="load"` and the metric `activity.load` use), `training_load` Garmin's figure when
  it gave one; totals for the full match set
  (not just the page).

#### `vibesynergy_activity`
One activity in depth.
- Params: `id`, `include` (subset of `summary, laps, splits, zones, intervals, weather,
  gear, device, sources, notes, curve, map, derived`; default `summary, laps, zones,
  derived`), `units`.
- Returns: summary; laps/splits; time in HR/power/pace zones (using the zones valid on that
  date); detected intervals; derived metrics (NP, IF, TSS, VI, EF, Pa:HR decoupling, TRIMP,
  aerobic/anaerobic effect, W′ balance minimum); weather; gear; sources and which one each
  value came from; `portal_url` to the map and charts. `map` returns an encoded polyline
  (simplified) plus start/end place names, not raw coordinates. `workout_steps`: for a
  Garmin structured workout, what was done per step (Garmin's step fields: intensity,
  duration, distance, heart rate, power, speed; a nested list becomes `<name>_count`), and
  each lap names its step in `extra.wktStepIndex`. `rounds`: the rounds of a HIIT, boxing or
  cardio class. Both are `[]` when Garmin has none. `efforts` (#125): the activity's own
  power curve (`power_curve`: best average watts for 5 s to 60 min, durations longer than
  the activity left out) and, for a run, its `fastest_splits` (fastest time and s/km over
  400 m, 1 km, mile, 5 km, 10 km and half marathon; stretches faster than running are
  left out). Computed from the stored stream, no Garmin call; both `[]` without a stream
  or channel. The period-wide curves are `vibesynergy_bests`.

#### `vibesynergy_activity_streams`
Per-second data, sized for context.
- Params: `id`, `channels` (time, distance, hr, power, cadence, speed, pace, altitude, grade,
  temperature, lat/lon, running dynamics (gct, vo, stride), developer fields), `range`
  (`{"from": "10:00", "to": "40:00"}` by elapsed time or `{"from_km": 5, "to_km": 10}`),
  `resample` (e.g. `10s`, `1min`, `100m`, or `max_points`), `format`.
- Returns: aligned columns; always a `result_set` so full resolution can be analysed
  server-side without transfer.

#### `vibesynergy_activity_analyze`
Analysis of a window within an activity (or the whole thing), server-side.
- Params: `id` or `input: rs_…`, `range`, `metrics` (default: avg/max/NP power, avg HR,
  HR drift, EF, decoupling, cadence, pace, grade-adjusted pace, time in zones).
- Returns: the metrics for the window, plus comparison with the rest of the activity.
  Use cases: "my HR drift in the last hour", "power on the final climb".

#### `vibesynergy_intervals`
Find and summarise work intervals.
- Params: `id`, `method` (`laps` | `auto` | `threshold`), `min_duration`, `target`
  (e.g. `power>=0.9*ftp` or `pace<=4:10/km`).
- Returns: interval table (start, duration, avg/max, HR response, recovery), consistency
  (fade from first to last), comparison with the planned workout if one was scheduled.

#### `vibesynergy_compare_activities`
- Params: `ids[]` (2–10), `align` (`time` | `distance` | `laps`), `metrics`.
- Returns: side-by-side summaries, per-lap/interval comparison, and differences; for the same
  route, split-by-split deltas.

#### `vibesynergy_similar_activities`
- Params: `id`, `by` (`route` (GPS overlap), `workout` (interval structure), `profile`
  (sport + duration + intensity)), `period`, `limit`.
- Returns: matches with similarity score and the key metric deltas; ideal for "am I getting
  faster on this loop".

#### `vibesynergy_activity_set_purpose` *(scope `diary.write`)*
- Params: `id`, `purpose` (`training`, `recovery`, `leisure`, `coached_by_me`, `race`,
  `test`, or null for automatic).
- Sets what the session was for. A training you give (`coached_by_me`) stays out of your
  own load. A `race` or `test` computes its thresholds as proposals (`thresholds` in the
  answer: `values`, `missing`, `proposed`); another purpose withdraws the open proposals it
  gave. Null on an automatic race or test mark undoes it for good (#84).

#### `vibesynergy_threshold_test` *(scope `read`)*
- Params: `id` (a marked test or race).
- Returns: what VibeSynergy computes from it, without writing: `test` (`ftp`,
  `run_threshold`, `css`), `values` (metric, value, unit, `basis`: which lap or stream window,
  the current value; `from` `lap`, `laps` or `stream`), `missing` (metric, reason —
  `no_power`, `no_laps`, `no_test_lap`, `no_heart_rate`, `same_as_current`, `not_higher`, … —
  and `why`, the reason in plain words), `protocol` (the lengths from the KB
  method and the fixed rules) and `proposals` (the ledger rows the activity gave). `vibesynergy_activity_set_coaching(id, is_coaching)` is the same switch for that
  one case: true = `coached_by_me`, false = `training`, null = automatic from the title.

#### `vibesynergy_bests`
Records and performance curves.
- Params: `sport`, `kind` (`power_curve` | `pace_curve` | `hr_curve` | `best_efforts` |
  `prs`), period (default `all`), `compare_period` (optional), `durations` / `distances`
  (optional custom points).
- Returns: best value per duration/distance with the activity it came from and date;
  with `compare_period`, the curve for both periods and the gap; modelled CP/W′ (critical
  power) and critical speed where enough data exists.

#### `vibesynergy_session_route`
The route of a planned run or ride, or one without a workout, without places: no coordinates and
no GPX. The athlete sees the map and downloads the GPX in the portal. The route of a workout goes
to the athlete's own Garmin by itself as a private course, unless the athlete switched that off in
the portal; one without a workout goes only on the athlete's tap.
- Params: `session_id` (or the id of a route without a workout, from `vibesynergy_routes`).
- Returns: `route` or null (`distance_m`, `ascent_m`, `surface_m`, `signals_at_m` = metres from
  the start to each traffic signal, `repeated_share`, `start` = the name of the place it starts,
  `params` with `hard_blocks_m`, `stops_in_blocks`, `crossings_at_m` and `crossings_in_blocks` =
  busy roads crossed without lights, and `blocks_estimated` = true when steps go
  by time, so the places are an estimate; `via` = the name of the saved place it passes,
  `via_on_map` = true when the athlete tapped a spot), `can_suggest` (a router is configured
  and the session is a run or ride outdoors), `wind` (the day's forecast on this route: `wind_ms`,
  and `against`, `behind` or `mixed` for `blocks`, `out` and `back`; null when light or unknown) `garmin` (`sent` = `this` when this route is
  on Garmin as a course, `earlier` when an earlier one of the session is, or null; `name`, `queued`
  = Garmin has it ready for the watch, `pending` = still being sent) and `starts`
  (the saved places: id, name, default start).

#### `vibesynergy_session_route_suggest` *(scope `plan.write`)*
Makes a route for a planned session and sets it at once; the session does not change.
- Params: `session_id`, `start_id`, `via_id` (a saved place to pass, an id from `starts`),
  `distance_km` (default: the planned length, else the
  planned time at the athlete's usual speed), `out_and_back`, `surface` (`any` | `paved` |
  `unpaved`), `hills` (`any` | `flat` | `hilly`) and `near_water` (preferences; `params.water_share` in the answer is the part
  along water), `route_id` (take this route the athlete has already, of the same sport, instead of
  making one), `undo` (true takes back the last change; `route` null: there was none before; the first line of a
  route without a workout cannot be undone, only deleted).
- Returns: the route as in `vibesynergy_session_route`. It compares four directions, or a
  few ways past the place of `via_id` (an error when it is too far for the length), and can
  take up to a minute.

#### `vibesynergy_routes`
All routes, the newest first: those of planned workouts and those without a workout (#1015). No
coordinates and no GPX.
- Params: `past` (default false: the routes of workouts from today on; true adds earlier ones).
- Returns: `routes` (`id`, `own` = true for one without a workout, `name`, `sport`, `date` of the
  workout, `distance_m`, `ascent_m`, `start` = the name of the place it starts), `can_suggest` (a
  router is configured), `deleted` (routes without a workout that can still be restored: id, name,
  sport) and `starts` (the saved places: id, name, default start).

#### `vibesynergy_route_make` *(scope `plan.write`)*
Makes a route without a workout and saves it at once. It never goes to Garmin by itself: the
athlete taps that on the Routes page.
- Params: `name`, `sport` (`Run` | `Ride`), `distance_km`, and `start_id`, `via_id`, `out_and_back`,
  `surface`, `hills` and `near_water` as in `vibesynergy_session_route_suggest`.
- Returns: `route_id`, `name`, `sport`, and `route` as in `vibesynergy_session_route`. For another
  line give `route_id` as the `session_id` of `vibesynergy_session_route_suggest`.

#### `vibesynergy_route_change` *(scope `plan.write`)*
Renames, deletes or restores a route without a workout.
- Params: `route_id` and one of `name`, `delete`, `restore` (a deleted route can come back for 30
  days). A course of a deleted route leaves Garmin some ten minutes later.
- Returns: `route_id`, `name`, `name_before`, `sport`, `deleted`.

#### Lab results *(scopes `lab.read`, `lab.write`)*
Lab results the athlete stored. Both rights are opt-in: no token or app has them unless its
owner adds them, and `read` does not include them.

- `vibesynergy_lab_results(test?, start?, end?)` (`lab.read`): the results, oldest first
  (`id`, `date`, `test`, `name`, `value`, `unit`, `ref_low`, `ref_high`, `outside` = `low`,
  `high` or null, `note`), and the common tests with their usual units.
- `vibesynergy_lab_result_set(id?, test?, value?, unit?, date?, ref_low?, ref_high?, note?,
  clear?, delete?, undo?)` (`lab.write`): a new result (`test`, `value`), or with `id` a change,
  a delete or an undo of its last change. The reference range is the lab's own, per entry.
  The same result stored again returns the existing one. Every change is kept with the values
  before and after.

Lab results are no metric: they are never published, shared or sent to Strava, Garmin or
intervals.icu, and `vibesynergy_sql` cannot read them. The audit log keeps the call without
the values. The AI coach inside VibeSynergy gets the latest result per test that is outside
its range, as a signal to weigh, never as a block. `public_insight` and `workout_name` of
`vibesynergy_coach_write` refuse a text that names a lab test, a listed one or one of the
athlete's own (INS-2).

#### Photos and videos *(scope `media.read`)*
Read-only access to the photos and videos of an activity (#114 stored them, #624 offers them
to apps). The scope is opt-in (see section 6 and the implementation status); a token without
it is refused with "This app isn't allowed to see your photos and videos." No tool here
carries file bytes.
- `vibesynergy_media_list(activity_id)`: the activity's visible items, oldest first. Each has
  `id` (the opaque `med_` id; the item's older id is accepted wherever an id is asked),
  `activity_id`, `visibility` (`private` | `share` | `public_candidate`), `kind` (`photo` |
  `video`), `caption`, `width`, `height`, `duration_s`
  (video), `mime`, `size_bytes` and `checksum_sha256` (of the original file as it came in),
  `origin` (`source`: where it was first seen: `vs`, `strava` or `garmin`; `also_from`: other
  places with the same one), `created` and `taken_at`, and `download.sizes`. An item the
  athlete hid is left out. Visibility does not hide an item from this scope: `media.read` is
  the athlete's own grant to look, so private items are listed and can be downloaded; share
  links, which are for other people, never show or serve a private item. Only
  `share` and `public_candidate` items are on a share link.
- `vibesynergy_media_show(media_id)`: the same fields for one item.
- `vibesynergy_media_download_link(media_id, size?)`: `size` is `display` (default for a photo)
  or `thumb`, and for a video `video` (default, the playable MP4) as well. Returns `url`,
  `mime`, `sha256` (of the bytes the address serves), `expires_at`, `expires_in_s` (300) and
  `single_use`. Fetch `url` with a plain HTTPS GET, once, before it expires; no
  Authorization header is needed.

How the download address works. It is on the install's public address under
`/vibesynergy/media/dl/<token>`, the host and path the MCP endpoint and the webhooks already use;
there is no new host or Funnel entry. The token is `<payload>.<mac>`: the payload is the media
id, size, expiry (five minutes), a random nonce and the asking connection, and the mac is
HMAC-SHA256 with a random per-install key in the secret store. The first successful fetch
writes an audit row keyed by the nonce's hash, so a second fetch, in parallel or after a
restart, gets `410`; an expired address gets `410`; an unknown, altered or foreign one gets
`404` with no detail; a video still being prepared gets `503` with `Retry-After` and the
address stays valid. What is served is the copy a share link serves (a JPEG at `display`
or `thumb` size, or the MP4 without the file's metadata): the camera's metadata, including
the GPS position, is removed, and the original file is never served by any route here.
Audit: each tool call is a row (client, scope `media.read`, media id, outcome), and so are
`media.link.issued`, `media.link.used` and `media.link.refused`, with the media id and the
client but never the token. A file is fetched whole; there are no Range requests on a used
address. Uploading, editing and hiding media are not part of this scope.

#### Adding photos and videos *(scope `media.write`)*
Adds a photo or video to an activity without bytes in MCP. The scope is opt-in; a token
without it is refused with "This app isn't allowed to add or change photos and videos." Three steps:
- `vibesynergy_media_upload_start(activity_id, kind, size, sha256, mime, caption?,
  strip_location?)`: everything is declared up front. `kind` is `photo` or `video`;
  `mime` is `image/jpeg`, `image/png`, `image/webp`, `image/gif`, `video/mp4` or
  `video/quicktime`; `size` in bytes (photos 30 MB at most, videos 500 MB); `sha256` the hex
  digest of the whole file; there is no visibility argument: an upload always lands as
  `private` and the athlete changes it in the portal; `strip_location` (default `true`) removes the camera's position from
  the original that is kept (a JPEG, PNG, WebP or GIF is rewritten without its GPS, XMP,
  IPTC and comment data, a JPEG also without anything after its end (a Motion Photo's video,
  secondary pictures), but is not re-encoded; a video is remuxed without its metadata); with `false` the original
  is kept as it came. The copies shown never have the position and the original is never
  served. Returns `upload_id`, `url` (the one-time upload address), `offset` (0), `size`,
  `expires_at`, `chunk_bytes` and `max_chunk_bytes`. When the activity already has this
  file (same SHA-256) it returns `state: duplicate` and the existing item, with no address.
- Send the file to `url` with `PUT`, in chunks, each with `Content-Range: bytes
  <first>-<last>/<size>` starting at the offset (one `PUT` without the header sends the whole
  file). The answer is `{offset, size, complete}`. `HEAD` or `GET` on `url` gives the offset
  (header `Upload-Offset`), so an interrupted upload continues from there; a chunk at the wrong
  place gets `409` with the right offset, a body past the declared size `413`. Calling
  `upload_start` again with the same declaration while the upload is open gives the same
  address back with how far it is; with a different caption, `mime` or `strip_location` it is
  refused until the upload is finished or has expired. A connection may have 10 uploads open
  at once; the 11th start is refused (audited as `media.upload.refused`).
- `vibesynergy_media_upload_finish(upload_id)`: checks that every byte is there, the size and
  the SHA-256, judges the type by the file's content (a name or `Content-Type` is not
  trusted) against the allow-list and the declared `mime`, strips the position when asked,
  stores it with the activity's photos and videos (the same pipeline as the portal) and
  returns what was stored (the fields of `vibesynergy_media_show`) with `state` `stored` or
  `duplicate` (the same file or, for a photo, the same picture was already there: nothing
  is stored twice). A failed check closes the upload with the reason; start a new one. Only
  the connection that started an upload can finish it.

The address. `/vibesynergy/media/ul/<token>` on the same public address as the downloads. The
token is `<payload>.<mac>`: the payload is the upload id, the mac is HMAC-SHA256 with the
install's link key over `ul:` and the payload (so a download address is never an upload
address). Only the SHA-256 of the token is stored. It works for chunks until the upload is
finished (then `410`), and for 15 minutes after the last accepted chunk (bytes arriving
within a chunk count), at most two hours in all (a chunk still streaming past that is cut
off with `410`); a chunk that finds the upload closed or moved meanwhile gets `410` or `409`
with the current offset; an unknown or altered address gets `404` with no detail. The access log shows it as
`[redacted]`.

Quota. A connection may start at most 1024 MB of uploads in any 24 hours (`[server]
media_upload_quota_mb` in the configuration changes it); the declared size counts while an
upload is open or finished, for a refused, expired or abandoned one the bytes that had
actually arrived. A start over the limit is refused with how much is used
and when room comes back.

Audit: each tool call is a row (client, scope `media.write`), and so are `media.upload.issued`,
`media.upload.used` (the first accepted chunk), `media.upload.finished` and
`media.upload.refused` (once per upload), with the upload id, client, sizes and reason but never
the address. Open uploads that are not continued are expired, and their part files removed, by
the scheduler's daily housekeeping and at every start.

#### Changing and hiding photos and videos *(scopes `media.write`, `media.delete`)*
Three tools act on one item (by its `med_` id). Changing and showing again are `media.write`;
hiding is its own scope, `media.delete`, so an app can be allowed to add and caption without
being allowed to remove. Both are opt-in; a token without them is refused ("This app isn't
allowed to add or change photos and videos." and "This app isn't allowed to hide photos and
videos."). Every answer is the stored item read back (the fields of `vibesynergy_media_show`)
plus `state` and `hidden`.
- `vibesynergy_media_update(media_id, caption?, visibility?)` (`media.write`): a new caption
  (an empty string clears it) and/or `visibility` (`private`, `share` or `public_candidate`;
  it only says who may see the item, nothing is published). `state` is `updated` or
  `unchanged`; naming neither is an error. The old values are kept in the item's history, so
  the athlete can undo the change in the portal.
- `vibesynergy_media_delete(media_id)` (`media.delete`): hides the item in VibeSynergy.
  Nothing is erased: the file and its history stay, the copy on Strava or Garmin is not
  touched, and nothing else hides media as a side effect. `state` is `hidden` or
  `already_hidden`.
- `vibesynergy_media_restore(media_id)` (`media.write`): shows a hidden item again (`restored`
  or `already_visible`); refused when the activity already has 60 items. A hidden item is not
  in `vibesynergy_media_list` or `_show`, so its id must come from an earlier answer.

Rights per connection. Settings → Sharing → Photos and videos lists each approved app and each
token with three switches: Look (`media.read`), Add and edit (`media.write`) and Hide
(`media.delete`). Apps and tokens with no right are folded away. Taking a right away works at
once: for a token it is removed from the token, for an app from what it was granted and from
each of its live tokens. Giving one needs the same confirmation as a new token (password or
passphrase); for a token it applies at once, for an app it only lets the app ask for it at its
next approval (the switch shows "may ask for it"). `POST /api/mcp/media_rights` does the
same (`client_id`, `scope`, `on`, `passphrase`). Under "Details" a connection shows its recent
photo and video events: its tool calls and downloads and uploads, and each change of its
rights, from the audit log (`GET /api/mcp/media_activity?client_id=`). The audit rows of a
scope change are `oauth.pat.scopes` and `oauth.client.scopes`, with the connection.
Publishing media out (`media.publish`) is not built; it waits for a target.

### 3.5 Training

#### `vibesynergy_training_load`
- Params: period (default `last_90d`), `sport` (default all), `model` (`banister` CTL/ATL/TSB
  default | `acwr`), `load_metric` (`tss` default, `trimp`, `garmin_load`).
- Returns: daily CTL/ATL/TSB (or ACWR), weekly load, ramp rate, current form band
  (fresh/optimal/overreaching), and Garmin's own training status/load balance for comparison.

#### `vibesynergy_intensity_distribution`
- Params: period, `sport`, `basis` (`hr` | `power` | `pace`), `model` (`3zone` | `5zone` |
  `garmin`).
- Returns: time per zone per week and total, polarisation index, share of low/moderate/high.

#### `vibesynergy_volume`
- Params: period, `granularity` (week default), `by` (`sport` default | `gear` | `workout_type`).
- Returns: time, distance, elevation, count, load per bucket, with totals and averages.

#### `vibesynergy_plan`
Planned vs completed training.
- Params: period (default `this_week` + next 7 days).
- Returns: scheduled workouts (Garmin calendar, training plan) with their
  structure, the matching completed activity if any, compliance (duration, intensity,
  target hit), and upcoming sessions.
- As built: default the last 7 days and the next 28; the active coaching plan(s); calendar
  entries (plan workouts, scheduled workouts, events) with status done / changed / missed /
  today / upcoming, matched to an activity of the same sport family that day. `changed`
  means that match differs by more than 25% in duration or distance, or the intensity
  differs. `this_week` and `week` on this tool are Monday to Sunday (other tools still treat
  `this_week` as Monday through today). Today's sessions; the next event and upcoming races
  with days to go; adherence (planned vs done, and a changed session is not counted as
  done). The shared `next_race` and `plan_phase` fields are also included. `races`,
  `next_event`, `supporting` and `next_race` each include `source` (`vibesynergy`),
  `source_id` and `race_id` (the race's id), `sport`, `priority` (A, B, C, or null) and
  `priority_origin` (`saved` when the race has a letter, else `unset`). Races are
  VibeSynergy's own (#111): a Garmin event or an intervals.icu `RACE_A/B/C` event is never
  read as a race. `next_race.is_primary` is true for the primary race: the next A race
  (#120). The soonest A race sets the phase; with no A race, the soonest race leads. The
  calendar is fetched `[calendar] lookahead_months` ahead (12 months when unset); Garmin
  drops past plan days from its replies, so every version is kept.
- `goal_outlook`: as in `vibesynergy_plan_model`, only with a plan that a holiday makes tight.
- The plan is VibeSynergy's own, and only that (#111): intervals.icu holds a one-way copy
  that it passes on to other services, and nothing in that copy (workouts, week notes,
  targets, races) is read as the plan. A change made in intervals.icu changes nothing in
  this tool, `vibesynergy_today`, `vibesynergy_week`, the dashboard or the AI coach's
  context. `plan_source` is `vibesynergy` when the window reaches `plan_start` (the first
  day with a planned session), else `garmin`. From `plan_start` on:
  - each planned session is an item with `source` `vibesynergy`, `source_id` and
    `session_id` the session id (for the plan writes below),
    `kind` `workout`, `ownership` `vibesynergy_plan`, `in_plan` true, a Garmin-style `sport`
    (`running`, `cycling`, `swimming`, `strength_training`, `walking`; the raw type is
    `extra.icu_type`) and `extra` with `description` (cue and steps), `duration_s` and
    `distance_m` when known, and, while the session has a copy in intervals.icu, `icu_id`
    (that event's id, for the activity pairing and Garmin delivery). A skipped session is
    not an item;
  - a Garmin scheduled workout that is a copy of a plan session is not a second item. It
    is listed on the session as `garmin_copies` (`source_id`, `title`, `sport`, `match`:
    `name` for the same day, sport family and name, `brick` for a part of a brick title,
    `plan_tag` for a title carrying the plan's id such as `(race27)` on a day with plan
    sessions, and its calendar `mirrors`). Garmin has no id that links the two;
  - any other Garmin workout (Garmin Coach's "Basis", "Drempel", one added by hand in
    Garmin) is not VibeSynergy's and is not shown (#153): it is in no list of this tool or
    of `vibesynergy_today`, `vibesynergy_week`, the horizon guard or the AI coach's context,
    and never counted. Its synced row stays in the database;
  - `weeks` come from the plan's own week notes and targets (`note.id` and a target's `id`
    are the plan's keys such as `race27:week:03`; a target has no `title`).
  Days before `plan_start`, and an install without a plan, keep the Garmin calendar as the
  plan, with `plan_source` `garmin` on each training item.
- `adherence` also has `changed` and `missed`. `planned` and `done` are unchanged in
  meaning.
- `weeks`: one row per Monday in the window that has a week note or weekly target in the
  plan: `start`, `end`, `note` (`id`, `title`, `text`) and `targets` (`sport`, `family`,
  `time_s`, `distance_m`, `load`, and `done_s` / `done_distance_m` from the activities that
  week), plus `time_s`, what the targets ask together. A plan the week calculation made takes
  strength out of the week's hours, so its running target has the strength sessions in it:
  `within_s` on a target says how many seconds, and `time_s` of the week counts them once. A
  target that an earlier plan left behind, for a sport the plan no longer has, is left out.
- Races: a VibeSynergy race is an item with `kind` `event`, `source` `vibesynergy` and
  `extra.ownership` `vibesynergy_plan`. A Garmin event on the day of a race (or linked to
  it) is its copy, named in `extra.garmin`; `intervals_id` is the id of its intervals.icu
  copy. Any other Garmin event is not shown (#153). Migration 0053 moved the races Garmin
  and intervals.icu held into VibeSynergy once; `vibesynergy plan import-races` repeats
  that copy for races VibeSynergy has not got yet, and never changes one.

#### `vibesynergy_plan_model`
The training plan as VibeSynergy's own model, the only plan. Read this before a plan write.
- Params: `start`, `end` (dates; default today to +13 days), `include_superseded` (default
  false: a skipped session that a revision, a gone event, a sync or a later change took out
  stays out of `sessions`; true lists it too, marked `superseded`; a session skipped by hand always
  stays, with status `skipped`).
- Also returns `empty_days` (#964; left out when every day has a planned session, or for more
  than 31 days): `days[]` without a planned session, each with `date`, `week_kind`,
  `chosen_rest_day` and `taken_out[]` (what the last change took off that day: `name`, `sport`,
  `moved_to`, `at`, `by`, `why`: the reason as the athlete or an AI coach wrote it, also for a
  session skipped or moved by hand), and a `note` on how to read it.
- `goal_outlook` (#1237), only with a plan from a template that a holiday makes tight for its goal:
  `state` (`tight`, or `not_enough` when it stays short of the goal since), `because` (`holiday`,
  while that holiday is in the calendar) and `text` (what the plan reaches of what the goal asks).
  Never say that such a plan reaches its goal.
- `planned_through` (#991) is the last day of the plan with a session, also after the window.
  A session whose exercises have a weight carries `weights` (#992): `filled_in` (exercises
  VibeSynergy filled in from earlier sessions), `written` (by the athlete or an AI coach) and
  `last_written` (`by`, `at`, `why` of the last change of its content, not of a move; left out
  when unknown). A written weight is a
  choice, not an error of the calculation.
- Returns: `plan_id`, `source` (always `vibesynergy`), `version` (the plan's current
  version, null without a plan), `sessions` in the window (`session_id`, `date`, `name`,
  `sport`, `status`, `description`: cue and steps as intervals.icu text) and the `weeks`
  the window touches (`week`, `monday`, `phase`, `kind`, `hours`, `note`, and `targets`
  per `sport` with `time_s`, `distance_m`, `load`, and `hours_detail`). `hours_detail`
  keeps the week's hours apart, in minutes: `target_min` (the hours target; null for a week
  without configured hours),
  `feasible_min` and `feasible_max` (what the week's counting sessions can hold within the
  knowledge base's limits per session; `feasible_max` null when a session has no maximum),
  `counted_min` (sessions that count toward the target), `non_counting_min` (core,
  mobility and fixed moments not chosen to count) and `reason`: null while the target lies
  within the feasible range, else `minima_above_target` or `maxima_below_target`. The fields
  are derived, not stored. The plan revision diffs (`weeks` of a revision) carry the builder's
  fields as `hours_detail.before` (the last revision that recorded them) and `.after`, also
  for a week where only the sessions change.
- Write with the five tools below. intervals.icu is no plan source (there is no
  `vibesynergy plan source` switch). `vibesynergy plan import` copies a plan that lives in
  intervals.icu into VibeSynergy once (it then leads); it never runs by itself.

The five plan writes share these rules (scope `plan.write`):
- `reason` is required and is stored with the new plan version, together with the author
  (the MCP connection).
- No tool writes to intervals.icu itself (#207): it only gets the copy of the plan.
- Every write makes a new plan version and returns its number as `version`. The change
  reaches intervals.icu (and from there Zwift) within minutes through the one-way mirror, while
  the athlete has that copy switched on (Settings → Sources → intervals.icu); a
  change made in intervals.icu itself is put back. Garmin gets its workouts from the plan
  itself, also when intervals.icu refuses a copy (#232).
- Keep the week's note, targets and sessions in step: change them together.

#### `vibesynergy_plan_session_set` *(scope `plan.write`)*
Create or change one session.
- Params: `reason`, `date`, `name`, `description` (intervals.icu step text: the cue first,
  then the steps; unknown steps are refused), `sport` (optional; intervals.icu's type such as
  `Run`, `Ride`, `Swim`, `WeightTraining`, `Workout`: `running`, `cycling` or `strength` is
  stored as that type, an unknown sport is refused with the allowed list), `session_id` (the session
  to change; omit to create one), `slot` (optional, for a new session's id; `ms1-swim`, `ms2-ride`, `ms3-run` link the
  sessions of one day into one multisport in that order, such as a triathlon).
- A `name` with a health detail is refused ([COACH_PROTOCOL.md](COACH_PROTOCOL.md), Privacy),
  except what the session's name already says. A body part as what to train is fine ("Stretch
  calves"); how it is, sparing it, its side, or a part in the
  name of a run, ride or swim ("Easy run, knee") is not. The same holds in `vibesynergy_plan_concept_write`,
  `vibesynergy_revision_tune` and `vibesynergy_event_workout`.
- Or `template_id` and `template_params` (from `vibesynergy_workout_library`) instead of
  `description` (#142): VibeSynergy builds the text from the current workout method and
  records the template, its parameters and the method version in the session
  (`workout.template`); `name` and `sport` default to the template's. A session whose text
  is exactly a template's workout under the template's name is recognised and recorded too.
  Only such sessions are rebuilt by `vibesynergy_workout_rerender`.
- Refused (#445), before anything is stored or proposed, when the session would not reach
  the watch: a strength, core or mobility session (`WeightTraining`, `Yoga`, ...) without a
  valid `[garmin]` block (exercise lines, or one group-class line such as
  `pilates "Pilatesles"`), or a run, ride or swim (also `TrailRun`, `MountainBikeRide`,
  `GravelRide`) without steps the plan can read. The error names what is missing and what to
  add (or a `template_id`), and points at the KB article `intervals-icu-workout-authoring`;
  write it again with the block or steps. The same refusal holds for every plan write (portal
  edit, chat change, revision, replan).
- Returns: `session_id`, `version`, `findings` (the plan checks on the week it touched, see
  `vibesynergy_plan_check`; information, never a refusal).

#### `vibesynergy_workout_rerender` *(scope `plan.write`)*
Build planned sessions again with the current workout method (#142), after an approved
change to the knowledge-base article `workout-method`.
- Params: `reason`, `from_date`, `dry_run` (default true), `approval_id`.
- Only sessions still `planned`, dated after today (never today or earlier), that a template
  built (written with `template_id`, or recognised); a session written or changed by hand
  stays as it is, and done sessions never change. A name the template gave follows the
  method; a name the AI coach gave stays.
- `dry_run` true returns `changes` (per session `session_id`, `date`, `name`, `before`
  `{name, text}`, `description`, `template`, `built_with`: the method version it was built
  with), and for a swim whose minutes differ from its steps at the athlete's CSS pace `retimed`
  (`minutes_before`, `minutes_after`; the content stays), `unchanged`, `not_from_a_template` and the method `version`. `dry_run` false writes
  each change as a `vibesynergy_plan_session_set` with its `session_id`: the athlete's own
  agent writes, the primary AI coach needs `approval_id`, otherwise each change is a plan
  proposal the athlete approves. The mirror takes the changes to intervals.icu, Zwift and
  Garmin. The CLI equivalent is `vibesynergy plan rerender --from <date> [--apply]`.

#### `vibesynergy_plan_session_move` *(scope `plan.write`)*
Move one planned session to another day.
- Params: `reason`, `session_id`, `date`.
- Returns: `session_id`, `date`, `version`, `findings` (the plan checks on the weeks it
  touched, see `vibesynergy_plan_check`).

#### `vibesynergy_plan_session_skip` *(scope `plan.write`)*
Take one planned session out of the plan. Its intervals.icu copy is removed; the session
stays in the plan's history. With `put_back: true` it does the reverse (#330): a skipped
session goes back in the plan exactly as it was before the skip (same workout, same day), and
intervals.icu and Garmin get it again. Refused with a one-line reason when its day is past,
or when it was changed (by a plan revision, for instance) or replaced on that day since the
skip. The same rights as skipping: an AI coach's put-back without `approval_id` is a proposal.
- Params: `reason`, `session_id`, `put_back` (default false), `approval_id`.
- Returns: `session_id`, `status` (`skipped`, or `planned` after a put-back), `version`.

#### `vibesynergy_plan_week_set` *(scope `plan.write`)*
Change one week in one plan version: its note (intent and structure) and its season layer
(#229). Only what is given changes. A week that is not in the plan yet is added.
- Params: `reason`, `week` (the plan's week number), and any of `note` (`""` clears it),
  `phase` (base, build, peak, taper, recovery, race, or the plan's own word), `kind` (`load`,
  `recovery`, `taper`, `race`), `hours` (hours per sport, `{"run": 3.5}`; sets the hours
  label too), `targets` (per sport `{"time_s", "distance_m", "load"}`; no values removes that
  target), `approval_id`.
- Returns: `week`, `version`, the fields that were set, `targets` and `findings` (the plan
  checks on that week, see `vibesynergy_plan_check`).

#### `vibesynergy_plan_preview`
What a change of the plan builder settings or of races and events would do to the season
plan (#245): a dry run of the same engine the change then runs; nothing is written.
- Params: `settings` (builder settings to change, keys as in
  `vibesynergy_plan_settings_set`), `races` (edits: `{"action": "add", "values": {...}}`,
  `{"action": "change", "race_id", "values": {...}}`, `{"action": "delete", "race_id"}`;
  `values` are the race fields: `kind`, `name`, `date`, `end_date`, `sport`, `distance_km`,
  `priority`, …).
- Returns: `plan`, `error`, `from_day` (the first affected week), `counts`, `sessions`
  (added, moved, changed, removed), `weeks` (per week phase, kind and hours before and after,
  with the session lists for the first weeks), `races` (per race the weeks around it before
  and after: taper and recovery), `warnings` (`large_beyond_horizon`, `setting` with its
  text, `kb_rule_missing`, `mobility`, `core`, `method`: the training method is not
  complete, or a choice goes against it; `block`: a race block that does not fit, with its
  `choices` (`finish`, `C`, `hours` with the hours, `accept`), #254), `blocks` (#254: per B or
  C race in another sport its race block: from which week, sessions before and while
  sharpening, the long session, taper weeks, hours it borrows, whether it fits, `text`),
  `new_sports` (sports a block adds that the athlete has not answered for: the suggested
  sport method and the ones on offer), `horizon_end`, `settings` (as stored now).

#### `vibesynergy_plan_settings_set` *(scope `plan.write`)*
Change the plan builder settings (#245): `goal` (`{"race": id}`, `{"new": {name, date,
distance}}` or, #339, `{"none": true}` for no main race; with plan templates on also a block without a race, #1226: `{"none": true, "block": "fit" or "base", "until": "<its last Sunday>"}` with `sport`), `training_days` (#339: the weekdays
0-6 you train, at least two; the others are rest days; the old `rest_days` is still read and
converted), `mobility` and `core` (#250, #339: `{"on": bool}`; how often, how long and
on which days come from the method's `[mobility]`/`[core]`; a fixed core or pilates moment,
and when the method's `[core] strength_counts` says so a strength session, counts as one of
the week's core sessions), `strength`, `hours_min`, `hours_max`, `hours_covers` (`all` training, the default, or
`endurance`: the hours cover swim, ride and run only, and strength, core, mobility and group
classes are counted apart), `rhythm` (`3:1`, `2:1`, and
`none` or `block` where the method has them), `taper_weeks`, `tests`, `method` (#253: the id
of a KB article `method-<id>`, topic `plan-methods`), `sport_methods`
(`{"run"|"ride"|"swim": id}`: the method that fills that sport's sessions), `block_sports`
(#254, `{"run"|"ride"|"swim": bool}`: whether a B or C race in that sport gets a race block
when the season's sport is another; default yes) and `race_blocks` (`{race_id:
"finish"|"accept"}`: the athlete's choice when a race block does not fit) and `preferences`
(#270, #335: the athlete's day preferences, soft; `swim_days`, `long_run_days` and
`long_ride_days`, each a list of weekdays 0-6 with `[]` for no preference (the brick goes with
the long ride); the method places every other session, and `vibesynergy_plan_session_move`
moves one.
`equipment` (#256: what the athlete cannot use, `{"off": [item], "away": [{"item", "from",
"to"}], "weights": {"dumbbells": [kg], "plate": kg}, "pool_m": metres}`, dates `yyyy-mm-dd`; the items are those of the workout method's `[swim_drills]
equipment` (such as `fins`) and `[strength_kit] equipment` (such as `barbell`), and the `kit` of the mobility and core exercises (`band`, `foam_roller`) and `[ride_power] equipment` (`power_meter`: without it rides go by heart rate and no FTP test is planned) and `[run_flat] equipment` (`hills`: without it a hill session becomes repeats on the flat) and `[swim_pool] equipment` (`pool`: without it the swims on those days are left out of the whole plan, not only of the coming 14 days, and come back when the pool does); a list you pass replaces that list, the other stays; `pool_m` is the length of the pool (10 to 100; null or left out: 25 on the watch): swims come out on whole lengths, except a test, and the Garmin workout counts with it; `weights` are the dumbbells or
kettlebells the athlete has and the smallest plate: a strength weight is rounded down to what they can make; of `weights` too, what you leave out stays, and an
empty list or null clears it). When only `equipment` changes, the season is not rebuilt: the planned sessions of the
coming 14 days are written again as one revision (its undo puts the choice back too), later ones
when they come near.
`agreements` is one change of the athlete's standing agreements about exercises: `{"set":
{"replace", "with", "workouts", "weeks", "from", "sets", "reps" or "time", "side", "rest_s"}}`
(the exercises by Garmin code or library name; `workouts` are template ids, left out for all;
`weeks` is `all` or `other`; with an `id` it changes that one), `{"stop": id}` or `{"vary":
{"strength"|"core"|"mobility": bool}}`. All planned sessions follow as one revision, and every
later plan does too.

`starting_point` (#1189; refused as an unknown setting on an install with
`VIBESYNERGY_PLAN_TEMPLATES=0`) holds the athlete's own
answers about where they are, for a plan from a template: `{"run"|"ride"|"swim": {"week":
minutes in a usual week, "longest": minutes of the longest session of the last month, "faster":
"never"|"sometimes"|"weekly", "sessions": how many a usual week has}}`. A field left out is read from the recordings; `null` is "I don't
know" and means a careful start. What `faster` means in minutes comes from the knowledge base.
The answers replace the earlier ones and count for a plan that starts within 30 days. On a plan
that is under way they are only kept: nothing is built and the reply has `answers_only: true`.
With `"again": "yyyy-mm-dd"` (a Monday) that plan starts again from there with the new answers,
as one revision whose undo puts the settings back too; `again` counts once and is gone from the
settings after that. For a plan from a template the undo of any change of these settings puts them
back. `days` and `estimated` per sport, as the reply shows them, say on which day an earlier answer
was given and which fields are an estimate and no answer (docs/design/plan-templates.md).

Input is checked at one entry, the same in the portal, chat and MCP, and a refusal names the
field (in Dutch in the portal when the language is Dutch): the yes-or-no settings (`strength`,
`tests`, `recent`, `mobility.on`, `core.on`) take a real boolean, 0 or 1, or the words
true/false, yes/no, ja/nee, on/off, and never the truthiness of other text; `hours_min` above
`hours_max` is refused, also after a partial change is merged with the stored settings; custom
distances are positive, finite kilometres; `goal` is one of `race`, `new` or `none`. A race that
leaves no full week to prepare, or more than 104 weeks ahead, is answered with that reason
instead of an empty or cut plan.

Options you leave out are completed by the training method (#804): rhythm, `taper_weeks`,
`strength`, `tests`, `mobility` and `core` take the method's own default (its `defaults`, its
rhythms and its add-on modes), the same values the portal form fills in when a method is picked
(`method_info[id].completed` in the builder's choices). What you chose or stored stays; a
partial change keeps the stored value of every option it does not name.

The choices must fit each other (#339), checked when the change touches `goal`, `sport`,
`distance`, `type` or `method`: the main race's sport sets the plan's sport (a trail race
also the type `trail`), the method's `[method] sports` and `distances` must hold the sport
and distance, and without a main race the method must say `no_race = true` (such as `stayfit`, #287). A set that does not fit is refused with the reason.

Choices that are not used are ignored (#335, #339): in `preferences` `run_days`, `ride_days`,
`brick_days`, `key_<sport>_days`, `test_days`, `open_water_days`, `easy_days`, `hard_days`,
`max_per_day` and every `*_time`; and `doubles` (two a day follows the method's
`[addons.doubles]`), `strength_place` (strength days follow the method's pattern) and
`mobility`/`core` `per_week`, `minutes`, `placement` and `days`. Echoed back unchanged they
are ignored, a new value is refused, and `[]` or `null` removes one. The plan ignores them
until then; the settings in the preview and in this tool's reply show only the kept keys,
with the stored old ones in `preferences_unused` (dotted for mobility and core, as
`mobility.per_week`), and the preview names them in a `preferences_unused` warning (`keys`,
`removed`). An older `longest` is read and moved to the long-session days (#290); the
keys you pass replace those keys, the others stay; a preference not met is a `preference`
flag with its text, and
`preferences` says where they landed). Only what you pass changes. Fixed moments (#249) are repeating events since #424: add them
with `vibesynergy_event_add` (kind `group_training` or `coaching_session`, with a
`session`); the plan builder reads every event with a workout as a fixed moment of its date,
and keeps a hard session off an event's hard day and the easy day after it (`hard_day`,
`day_after` of the KB article `event-kinds`). The fixed moments stored before were turned into
events once (their own details in `links.fixed_moment`). A plan tool: the athlete's own agent writes at once, and so does the primary AI
coach with `requested_by_athlete=true` and `request_ref` (his words, or `comment:<id>`);
otherwise it is a proposal. A written change rebuilds the season from the first affected
week at once (a revision whose reason and notice quote the request) and queues the replan.
- Params: `reason`, the settings above, `requested_by_athlete`, `request_ref`,
  `approval_id`.
- Returns: `settings`, `changed`, `written`, `revision`, `revision_counts`, `flags`,
  `queued`, `plan_note` (why the builder could not run, if so).

The race and event writes (`vibesynergy_race_add`, `vibesynergy_event_add`,
`vibesynergy_race_update`, `vibesynergy_race_delete`, `vibesynergy_race_set_priority`) take
the same `requested_by_athlete` and `request_ref`. A written race or event never rebuilds the
plan (#424): `revision` stays null and no replan is queued; when the athlete asks, revise
only the weeks around it (for a race the taper before it and the recovery after it, from the
KB season method) through a plan concept with a preview. The portal gives a race's weeks as
`weeks` (`first`, `last`, `taper_weeks`, `recovery_weeks`, `easy_days_before`,
`recovery_days`).

#### `vibesynergy_plan_revisions`
The plan's revisions (#229), newest first: `id`, `cause`, `reason`, `status` (`applied` or
`reverted`), `version`, `flags` (`large_beyond_horizon` with `weeks`, `sessions` and `days` beyond the
horizon, counted apart; `no_clear_cause`, `setting` with
`setting`, `chosen`, `used`; `kb_rule_missing` with `rule`), `weeks` (per week before and
after: phase, kind, hours, targets, sessions added, changed, moved and removed) and
`comments`. Read the comments before you change the plan again. A flag `interrupted`: a
newer change stopped the AI coach's fine-tuning of that revision (#267). `progress` (#267):
whether a revision runs now (`state` `idle`, `running` with `step` 1 to 3 and `phase`
`builder`, `coach` or `mirror`, or `done` with its `outcome` for a few minutes), when it
started, its `revision`, how many changes wait for it (`held`) and a one-line `summary`.
While one runs, the plan tools, race and event tools and `vibesynergy_plan_settings_set`
answer `queued_behind_revision: true` with `revision_progress`: the change is carried out
when the revision ends; do not send it again.
- Params: `revision_id` (one revision with every item's full state before and after),
  `limit` (default 5).

#### `vibesynergy_plan_revision_revert` *(scope `plan.write`)*
Undo a whole revision in one new plan version. An item changed again since, or now in the
past, is kept and listed in `kept`. A plan tool: an AI coach's undo is a proposal unless
approved.
- Params: `reason`, `revision_id`, `approval_id`.
- Returns: `revision`, `version`, `restored` (counts), `kept`.

#### `vibesynergy_plan_replan_preview` *(scope `read`)*
What the plan builder's replan would do (#643): the deterministic step the built-in AI
coach's replan task starts with, as a dry run of the one season engine from a day on.
Nothing is written. The engine reads the builder settings, races, limits and recent training
and rebuilds the season layer from that day; past days, agreements and hand edits stay,
unless `release_agreed` is set. A coached group training that was filled from RunSynergy keeps
its workout.
- Params: `from_date` (default next Monday; not in the past), `to_date` (a local replan for a
  small change such as a B or C race: the sessions after that day stay exactly as stored, the
  long-session growth, test spacing and hours cap are recomputed only up to it, and what the
  build would have changed later is named in `warnings` as `beyond_window`, not applied. When that day
  falls midweek, a session the build would move past it stays where it is: nothing is lost),
  `release_agreed` (default
  false: also rebuild the weeks that are agreed only because a plan revision was applied, the
  answer to the `hours_cap` flag; the athlete's own single-session edits and hand-made
  sessions stay; after an undo the same weeks can be released again).
- Returns: `from_day`, `to_day`, `horizon_end`, `release_agreed`, `released` (the `weeks` lines of the
  agreed weeks that would change), `counts`, `sessions` (added, moved, changed, removed),
  `weeks` (phase, kind and hours before and after, the sessions listed for the first weeks),
  `warnings` (a chosen setting that did not fit, a missing KB rule, a race block that does
  not fit), `start_point`, `blocks`, `error` (no plan, no race), `blocked` (null, or what the
  rebuilt plan lacks of the goal: `gaps` with `what`, `sport`, `reached` and `asked`, and the
  fixed `moments` that take hours; such a plan is not stored) and `token`: a digest of
  the params, the plan's base version (newest revision, builder settings, races) and this
  result. Send it as `preview_token` to `vibesynergy_plan_replan_apply`.

#### `vibesynergy_plan_replan_apply` *(scope `plan.write`)*
Run the same replan for real, as one plan revision (cause: the given reason, one undo with
`vibesynergy_plan_revision_revert`; the athlete gets a notice only of a revision they did not make
or ask for). It changes no setting and no race; fine-tune
the revision with the plan tools afterwards. A plan tool with the plan tools' approval rules:
the athlete's own agent writes at once, the primary AI coach needs `approval_id`, an advisory
coach (or a call without approval) is stored as a proposal (`written: false`). A whole-season
rebuild is never applied from a chat agreement (`held_because: tool`). While another revision
runs, the call waits for it (`queued_behind_revision`). The built-in runner's once-a-day
batching is a cost rule for API runs: it decides when `coach.due` of task `replan` appears,
not whether an agent may apply.

`release_agreed` (default false) rebuilds the weeks that are agreed only because a plan
revision was applied, which a settings change does not reach (the `hours_cap` flag says so).
The athlete's own single-session edits and hand-made sessions stay. Preview it first
(`released`). With `release_agreed`, `requested_by_athlete` and `request_ref` (his words, or
`comment:<id>`) the primary AI coach writes at once, as for a builder setting he asked for:
one revision with undo and his request in its reason. Without them the same call needs
`approval_id`, or is stored as a proposal (`written: false`) that the athlete accepts under
Waiting for you, which reads "the weeks you agreed to included". The athlete's own agent
writes at once. A chat agreement (`athlete_confirmed`) never applies it (`held_because: tool`).
- Params: `reason` (required), `preview_token` (the `token` of the preview with the same
  `from_date`, `to_date` and `release_agreed`: when the plan, the settings or the races
  changed since, nothing is written and the answer is `written: false`, `changed: true` and
  the new `preview` with its token; without it the replan runs as before), `from_date`,
  `to_date` (as in the preview), `release_agreed`, `requested_by_athlete`,
  `request_ref`, `approval_id`, `due_key` (the `idempotency_key` of
  the `coach.due` of task `replan` being answered: the run is logged as "mcp agent" at no
  cost, its pending changes are taken and the built-in coach does not replan that batch
  again, also when the call became a proposal that the athlete approves later; sent again
  with the same key nothing is built twice), `athlete_confirmed`, `confirmation`,
  `idempotency_key`.
- Returns: `written`, `revision`, `version`, `from_day`, `to_day`, `counts`, `warnings`, `kept`,
  `release_agreed`, `released` (the Mondays of the agreed weeks built again),
  `stale_notes` (Mondays whose week note no longer fits; the AI coach's rewrite is queued),
  `season` and `findings` (the plan checks on the weeks it touched, for you to weigh). A
  repeated `due_key`: `written: false`, `replay: true`, the earlier `revision` and `run_id`.

#### `vibesynergy_plan_check`
Check the plan as it is now against the plan invariants (#382): the checks the plan
builder's audit runs on its draft, here on any stored plan, whoever made it (the builder, an
AI coach, another app, the athlete by hand). Information for the AI coach to weigh with the
athlete: no finding blocks, refuses or changes anything.
- Params: `revision_id` (only the weeks that revision touched), `from_week` and `to_week`
  (a range of plan weeks); neither: the whole plan.
- Returns: `plan_id`, `weeks` (the range checked), `findings`, `counts` (per severity),
  `checked` (the invariants that ran), `not_checked`, `coverage` and a `note`; with
  `revision_id` also `revision` (`id`, `status`).
- `coverage`: how much of the rule set ran: `rules` (all), `checked`, `partly`,
  `not_checked`, `not_applicable` (rules about the knowledge base or the builder's own run),
  `findings` and a `statement` (`en`, `nl`). No finding is no approval for the rules not
  checked: quote the numbers.
- Per finding: `id` (the invariant), `where` (`week`, `monday`, and for a session `date`,
  `session_id`, `name`; `also_on`: other days with the same session text), `found` (what was
  found in plain words, `en` and `nl`), `seen` (the raw line), `check` (the invariant in one
  line), `severity` (`likely a problem` or `worth a look`), `named` (the plan's own notes
  already tell the athlete) and `rests_on` (the knowledge-base rule or method value, with its
  reason, or the athlete's setting).
- `not_checked`: each invariant that did not run, or ran on part of the plan, with what it
  lacks. A check is skipped rather than guessed: a stored session keeps no role when it was
  written by hand, a week without a stored kind is not checked as a load or recovery week,
  and checks about the builder's own run (`season.builds`, `season.deterministic`,
  `input.named`, `revise.*`, `kb.*`) never run on a stored plan; `block.sized`,
  `limit.reaches_sessions` and `sport.recent_floor` need what a stored plan does not keep, and
  `goal.tight_named` is about a new plan from a template.
  The hours fields, the strength dose, stop and placement, the CSS set and the race-pace
  long run do run on a stored plan, but not over a week (or the build and peak weeks) that
  holds a done or skipped session, because the stored plan keeps only the planned ones. Every item
  has `ids` (the invariants, or for an error the check that raised) and `why` (`en`, `nl`),
  and where it applies `missing` (what the plan lacks), `partly` (it ran on the rest of the
  plan), `sessions`, `weeks` or `races` (a race without a set priority: the race checks used
  the proposed one) and `error` (the error's type, when a check raised on this plan). The
  plan's own notes count as `named` only from revisions still applied, and only where their
  week, day or session is still in the plan.

#### Concept plans: `vibesynergy_plan_concept_open`, `_write`, `_check`, `_submit`, `_discard` and `vibesynergy_plan_concept`
A concept is a staged plan for a date range (#382). An AI session opens one with the
athlete's request, writes weeks and sessions into it, checks it, shows the athlete the
preview, and submits it as one plan revision or keeps it as a concept. Until it is
submitted it changes nothing in the plan, the calendar copy or a device. The concept keeps
its items in the shape a revision takes (`query/plan_concepts.py`); the preview and the
check work on the plan as it would be once applied, without writing it.

- `vibesynergy_plan_concept_open` *(scope `plan.write`)*: `start`, `end` (days after
  today, at most 400 days), `request` (what was asked, in the athlete's words),
  `request_ref` (the athlete's own message it rests on: `comment:<id>` of his comment on a
  change, `reply:<id>` of his reply in the coach feed, or `chat:<id>` of his message in the
  chat with the AI coach; the message must exist and be his, and its text is the request
  when `request` is empty), `choices` (the preset choices of the request, an
  object), `start_from`, `title`. `start_from` `stored` (default): only what is written
  changes. `empty`: on submit every planned session of the range after today that the
  concept does not write is taken out, every week of the range that has not started keeps
  only the fields the concept writes (phase, kind, hours and note it does not write are
  cleared), and every target of those weeks it does not write is taken out. Either way
  agreements, sessions the athlete made himself and what was added to the plan after the
  concept was opened stay. The concept records its author, the plan version and the
  range's sessions, weeks and targets at that moment. Without a plan the concept is for
  the first plan, made when it is submitted. Returns `concept` with its `id`. At most 20
  concepts are open at a time.
- `vibesynergy_plan_concept_write` *(scope `plan.write`)*: `concept_id`, `sessions`,
  `weeks`, `targets` in the shapes of `vibesynergy_revision_tune`. A week's fields add to
  what the concept has for that week; a target or a session replaces the concept's one with
  the same week and sport or session id; `{session_id, remove: true}` takes a stored session
  out, or drops one the concept added. A new session gets its id here (in `weeks[].added`).
  Every item lies in the concept's range and is checked as a plan write is (steps
  understood, complete on its own, not on or before today); the concept is kept only when
  all of it can be applied. `drop` forgets the concept's own change, so the stored plan
  stays as it is there: `{session_id}`, `{monday}` (its fields for that week) or
  `{monday, sport}` (its target); that differs from `{session_id, remove: true}`, which
  takes a stored session out. Only the concept's author or the athlete's own agent writes
  into it. Returns `concept`, `counts`, `weeks` (per week added, changed, moved, removed)
  and `left_out`.
- `vibesynergy_plan_concept` *(scope `read`)*: without `concept_id` the concepts
  (`status` `open` by default, or `submitted`, `discarded`, `all`), newest first, without
  their items. With `concept_id` the preview: `concept` (request, choices, `items`),
  `weeks` and `counts` (the revision it would be against the stored plan), `flags` (what
  the revision's entry would say), `ownership` (changes that touch an agreement or a
  session the athlete made himself, each with `why` `agreement` or `own_session`),
  `changed_since_open` (stored sessions, weeks and targets of the range changed or added
  after the concept was opened, each with `effect`: `overwritten` or `removed` by the
  submit, or `kept` when it was added later and the concept starts empty; to inform, it
  blocks nothing), `left_out` (items that moved into the past since they were written:
  sessions on or before today, weeks that ended; left out of the submit, not refused),
  `first_plan` (the submit makes the first plan) and `plan` (the range as it would be: per
  week `phase`, `kind`, `hours`, `note` and its sessions). `full=true` adds `changes` with
  every state before and after.
- `vibesynergy_plan_concept_check` *(scope `read`)*: the findings of
  `vibesynergy_plan_check` on the plan as it would be once the concept is applied, in the
  concept's weeks and season-wide, in the same shape, plus `concept_id`, `counts_changed`
  and `left_out`. A finding is information only. `refused` is something else: why the submit
  would not be stored as it is now (half a combined workout, say); fix that first. Each finding also has a `key`, a
  `status` (`open`, `accepted` or `asked`, from `vibesynergy_plan_concept_mark`) and its
  `reason` or `question`. `fixed` counts findings marked fixed that are gone, and `verdict`
  is what the concept's card leads with: `ready` (nothing open), `choices` (`choices`: the
  questions for the athlete) or `working` (`open` findings; `reasons`). Code only counts; it
  decides and blocks nothing.
- `vibesynergy_plan_concept_mark` *(scope `plan.write`)*: `concept_id`, `marks`: per finding
  `key` (from the check), `status` and optionally `reason` or `question`. `fixed`: the
  concept was changed (a finding that still shows stays open). `accepted`: it stands, with a
  one-line `reason` (required); the athlete sees it only under Details. `asked`: a real
  conflict or important choice put to the athlete as a question (the same `question` text
  for findings one question settles); at most 3 questions at once. Marks live with the
  concept, change neither its version nor the plan, and only its author or the athlete's own
  agent sets them. Returns the check as it stands.
- `vibesynergy_plan_concept_submit` *(scope `plan.write`)*: `concept_id`, `reason` (the
  entry's text for the athlete), `approval_id`, `athlete_confirmed`, `confirmation`. It
  applies as one plan revision through the
  same path as every revision (`plan_revision.apply`): one plan version, cause `build` with
  the concept id and the request, the change-log entry and notice, undo with
  `vibesynergy_plan_revision_revert`, comments, and the copy to intervals.icu and Garmin as
  for any revision. Who applies at once: the athlete's own agent; the primary AI coach with
  `approval_id` (the approval is taken only when the revision is applied, not when the
  submit waits or fails); VibeSynergy's own AI coach (`coach-runner`) when the concept's
  `request_ref` is a comment, reply or chat message the athlete wrote, at most 48 hours old and not used
  by an earlier submit (its use is recorded as `plan.request_ref.used` in the revision's
  transaction, so one message carries one submit); an app set as primary AI coach
  when the athlete switched on "May apply plan changes I agreed to in the chat" for it and
  the call carries `athlete_confirmed=true` and his words of yes in `confirmation`
  (audited as `plan.chat_change.apply`). Otherwise, always for an advisory AI coach, and
  always for a concept made for "make my plan" in the chat (`request_ref` the chat message
  that started that function, #382),
  nothing changes and the answer is `status: concept` (the athlete applies it himself; a
  chat concept with Doorvoeren under its preview, which also marks his message used).
  Only the concept's author or the athlete's own agent submits it. The concept is marked
  submitted in the revision's own transaction while it is still open, so it makes one
  revision at most; without a plan the first one is made in that transaction (undoing the
  revision leaves it empty). Items that moved into the past are left out (`left_out`).
  Sessions it writes carry `workout.origin` `concept`, so they never count as the
  athlete's own later. Unless the athlete's own agent
  submits, a change to an agreement or to a session the athlete made himself is left out of
  the revision and stored as a proposal for the matching plan tool (`proposals`, each with
  `proposal_id` and `link`). While a revision runs nothing is submitted (`status: waiting`).
  Returns `status` (`applied` or `nothing_changed`), `revision`, `version`, `counts`,
  `held` (counts), `held_changes`, `left_out`, `changed_since_open`, `flags`, `weeks`,
  `proposals`.
- `vibesynergy_plan_concept_discard` *(scope `plan.write`)*: `concept_id`; the concept
  stays listed as `discarded` and changed nothing. Only its author or the athlete's own
  agent discards it. Keeping a concept for later needs no call: it stays open.

#### `vibesynergy_revision_comment` *(scope `coach.write`)*
Add a comment to a revision; it changes nothing in the plan.
- Params: `revision_id`, `text`.

#### `vibesynergy_changes`
Changes applied without approval (#236), plan revisions and knowledge-base changes in one
shape, newest first: `subject` (`plan_revision` or `kb_change`), `id`, `title`, `at`,
`author`, `status` (`applied` or `reverted`), `reason`, `cause` (a revision's cause and
flags, or a KB change's grounds), `diff` (`{"kind": "weeks", "weeks"}` or `{"kind":
"lines", "fields"}`: the changed lines only), `undo` (`available`, or `why` not:
`reverted`, `changed_since`, `new_source`), `comments` (with `read_at` and `answer`) and
`link`. A KB change also has `kb` (`kind`, `target`, `article`, `version`,
`base_version`, `proposal_id`).
- Params: `subject`, `change_id` (one change; needs `subject`), `limit` (default 5).

#### `vibesynergy_change_comment` *(scope `coach.write`)*
Comment on an applied change, or with `answer_to` answer one of the athlete's comments on
it (stored with that comment, which is then read). It changes nothing; a follow-up change is
a new change with its own entry.
- Params: `subject`, `change_id`, `text`, `answer_to`.

#### `vibesynergy_revision_tune` *(scope `plan.write`)*
Only in the AI coach's replan run inside VibeSynergy (task "Schema herzien", #229);
refused anywhere else, so over MCP use the plan tools. Fine-tunes that run's revision,
applied at once: the changes go into the same revision (`plan_revision.amend`: one entry,
one notice, one undo; the revision's `tuning` lists them). Without a revision yet, the first
call makes one with the run's cause. In a run about a complaint, missed weeks or poor
recovery nothing is applied: the call is stored as one proposal the athlete decides on
(`status` `waiting`, `proposal_id`, `change`), and a second call takes its place. Comments get `read_at`, `read_run_id`, `answer` and
`answered_at`.
- Params: `reason`; `sessions` (`{session_id?, date, name?, sport?, description?,
  template_id?, template_params?}` or `{session_id, remove: true}`), `weeks` (`{monday,
  note?, phase?, kind?, hours?}`), `targets` (`{monday, sport, time_s?, distance_m?,
  load?}`), `answers` (`{comment_id, answer}`).
- Returns: `revision`, `changed` (counts), `flags`, `weeks`, `answered`, `findings` (the plan
  checks on the weeks this call touched, see `vibesynergy_plan_check`).

#### `vibesynergy_plan_target_set` *(scope `plan.write`)*
Set one weekly target for a sport.
- Params: `reason`, `week`, `sport` (`run`, `ride`, `swim`, …), and any of `time_s`
  (seconds), `distance_m` (metres), `load`. With none of the three the target is removed.
- Returns: `week`, `sport`, `version` and the values that were set.

#### `vibesynergy_today`
One call for "how should I train today?".
- Params: `date` (optional, default today).
- Returns: check-in or `"missing"`, open complaints and today's pain, recovery in words and
  numbers, load (form, ACWR, ramp), today's and tomorrow's items (id, owner, editable),
  the last three days done, the A race and any B race with the phase, the dashboard verdict
  and attention list, the safety floor (level, rules, text), this coach's last entries and
  freshness, and stale-data warnings. `planned_today` is the first session today.
  `sleep_check` (#100): the night's automatic sleep check with the user's choice on top,
  or null when there is nothing to say: `state` (`suspect`: ask, still counts;
  `incomplete` or `bad`: the metrics in `not_counted_metrics` are out of the safety floor
  and the baselines), `auto_state`, `override` (`incomplete`, `ok` or null), `headline`,
  `reasons` (sentences), `effect`, `metrics`, `rules`, `checked_at`. Relay it as
  uncertainty about the night, not as a short night.
  `readiness_parts` (#125): the morning readiness `score` with `score_counts`, and its
  `parts` (`key`, Garmin's `pct`, `counts`), or null. After a bad or incomplete night the
  parts from that night do not count; `recovery_time`, `acute_load` and `stress_history` do.
  `date_label` is `dd-mm-yyyy`; other dates stay ISO. Items carry `source` and `in_plan`;
  `plan_source` says where the plan comes from (`vibesynergy`, or `garmin` before the plan
  starts or without a plan; never intervals.icu, #111). Garmin workouts that are not
  VibeSynergy's (Garmin Coach, added by hand) are not shown, in `today` nor in `horizon`
  (#153; see `vibesynergy_plan`).
  `advice` is the day's current advice, the same as the dashboard, the Coach page and the
  mail (#89): `source` `ai` (the newest valid AI advice decides `level` (colour),
  `safety_level`, `reasons` and `advice`) or `rules`; `mode` is the athlete's setting (`ai`,
  `rules`, `off`); `fallback` `{reason, text}` says why the rules give it (`no_run`,
  `run_failed`, `contract`, `ai_off`, `unavailable`, `new_signal`, `limit`: new data and the
  daily maximum of updates reached, #90); `updating` says a newer advice is on its way
  (`kind` `waiting` with `changes` for new data, `running`, `new_signal`, or `stale`);
  `rules` and `differences` are the rules' own outcome beside the AI. `entry` says when the
  AI advice was written, its `trigger`, what came in before it (`changes`: `sleep`, `hrv`,
  `checkin`, `note`, `injury`, `activity`, `plan`, `revision`, `reply`) and what really changed against
  the version before (`differences`: colour, safety level, sessions). `versions` lists every
  version of the day's advice, newest first (#90): one current advice per target day; the
  evening review's advice is for tomorrow. It is the day thread (#115): each version has
  `version`, `of`, `status` (`current`, `replaced`, `invalid`), `replaced_by` and
  `changed_because`, the same list and order as the start page and the Coach page.
  `continuity` lists the continuity check's gaps (#115).
  `verdict` is its short form. `safety` stays the rules' outcome, which a coach's own
  `safety` is checked against in `vibesynergy_coach_write`.

#### `vibesynergy_week`
Monday to Sunday, planned against what was done.
- Params: `week` (default `this_week`, or an ISO week such as `2026-W42`).
- Returns: each session (title, sport, duration, distance, ascent, intensity, status
  done/changed/missed/today/upcoming, matched activity) and totals.
  Saturday and Sunday are included when today is Friday. Also `plan_source`, `note` (the
  plan's week note: `id`, `title`, `text`, or null), `targets` (weekly time targets
  per sport with `done_s`, as in `vibesynergy_plan` `weeks`). Garmin workouts that are not
  VibeSynergy's are not shown (#153).
  Also `empty_days`, as in `vibesynergy_plan_model`.
- `progress` (the start page's week card, `query/week_progress.py`): `season`, `note`
  (`title`, `focus`, `text`), `sports` (per sport `target_s`, `planned_s`, `goal_s` with
  `basis` target/planned, `done_s`, `done_distance_m`, `done_load`, `remaining_s`,
  `remaining` workouts, status `counts`; in metres, where the plan sets a distance for the
  sport: `goal_distance_m` (the week's distance target without optional sessions, else the
  required sessions), `expected_distance_m` (where the plan says you should be by now; once the week is over the whole
  goal, null mid-week when the sessions carry no distance),
  `done_distance_m`, and `distance_state` (ahead/on_track/behind, the share of the week-on-track
  threshold) with `behind_m`), `sessions` (each planned workout with `planned`
  and `actual` duration/distance/load (the planned load as the projection counts it),
  `match` paired/day_sport, `compliance` (time done against time planned), `rpe`/`feel`; activities outside the plan have status `extra`), `counts`
  and `totals` (time, and the same distance fields summed over the sports with a distance
  goal). A training you give (kind coaching) counts for a plan workout of that sport
  and day only when nothing of your own matches.

#### `vibesynergy_plan_vs_done`
Plan against done per Monday-to-Sunday week and per training phase, the numbers the
Training → Form → Plan against done page shows (`query/planning.py`, built on `week_progress`).
- Params: `start`, `end` (dates; their Mondays count) or `weeks` (default 12, at most 52,
  ending with this week).
- Returns: `weeks` (per week `goal_s`, `done_s`, `done_pct`, `planned_load` (of the
  workouts that are not optional, as the projection counts them) and `done_load`
  (VibeSynergy's own load; a session recorded twice counts once, as in the fitness),
  status `counts`, `sessions_done_pct` (done of the planned workouts
  whose day passed), `compliance_avg` (time done against time planned, of the planned
  workouts that were done),
  `number`/`phase`/`kind` from the weekly note, and `sports` per sport with `goal_s` and
  `basis` target/planned), `phases` (the same totals per phase) and `totals`.

#### `vibesynergy_race_predictions`
Predicted race times for 5 km, 10 km, 15 km, 10 miles, half marathon, marathon and 50 km.
- Returns `predictions`: per distance `key`, `distance_m`, `seconds`, `pace_s_per_km`,
  `certainty` (`high` | `medium` | `low`: how far it extrapolates, how old its evidence is),
  `from` (`kind` `threshold`, one hour at the confirmed run threshold pace, or `effort`, the
  fastest time over a distance in the run streams of the last 12 weeks), `change_s` against
  six weeks ago (only between the same kind of evidence) and `garmin` (Garmin's own
  prediction, last 14 days).
- Method: Riegel, exponent 1.06 up to the half marathon and 1.08 beyond it; the fastest
  prediction from evidence within 4.5x of the distance counts.

#### `vibesynergy_projection`
A projection, not a measurement: fitness, fatigue and form per day from today to the last
upcoming race (or the plan's end; at most 300 days) if the plan is done as written, run
through VibeSynergy's model (`fitness_model.project`) from today's values.
- Returns: `rows` (`date`, `load`, `ctl`, `atl`, `tsb`, `form_pct`, `form_zone`), `races`
  (each upcoming race with its projected values on race day), `basis` (sessions counted
  from their steps and intensity (`planned_load`), sessions without steps counted at the
  athlete's own recent load per hour for that kind of session, weeks without a workout to
  count: what is left of their target spread over their days, the overall rate used; optional
  workouts are left out),
  `assumptions` and `label: "projection"`. It follows the plan as soon as it changes.

#### `vibesynergy_model_run_write` *(scope `coach.write`)*
Store one personal-model fit.
- Params: `model_id`, `params` (JSON object), `report` (markdown), optional
  `started_at` and `finished_at` (ISO 8601; a time without a zone is read in the
  athlete's timezone). Omitted times are the moment of the call.
- The author is the MCP connection (`created_by`), not an argument.
- Returns the stored run. `diff` is null on the first run of that model. Later runs
  store `{previous_id, added, removed, changed}` against the latest run of the same
  model whose start is at or before this one. A backfilled run does not rewrite
  diffs already stored on later runs.

#### `vibesynergy_model_runs` *(scope `read`)*
- Params: `model_id`, `period` (default `all`), or `start`/`end`.
- Returns runs whose start falls on a local date in the period, newest first, each
  with the diff stored at write time.
- `model_id="ai_coach"` (#260): the AI coach runner's cost and cache report instead
  (default `last_30d`): `jobs` per task, provider and `reasoning` level (#291; runs, input, output, cache write and
  read tokens, cost, `hit_rate`), `total`, `keep_warm` (calls, cost, how many were followed
  by a run, `saved_usd`, the last decision with its cost against a new cache write) and
  `prefix_rebuilds` (when the shared cached prefix was written again and which parts
  changed). See [COACH_RUNNER.md](COACH_RUNNER.md#prompt-caching-260).

#### `vibesynergy_fitness`
Fitness markers over time.
- Params: period (default `last_365d`), `markers` (default all: VO2max run/ride, FTP, LTHR,
  threshold pace, CP, endurance score, hill score, race predictions, fitness age).
- Returns: time series of each marker with the date and source of every change.

#### The `[garmin]` block
Strength and pilates sessions carry their Garmin steps in a `[garmin]` block in the
description (syntax in `query/garmin_strength.py` and the KB article
`intervals-icu-workout-authoring`). A plan write refuses a block with an exercise outside
Garmin's library or a malformed line. VibeSynergy then delivers the session to Garmin itself (below).
A mobility session (#126) starts its block with `sport mobility` (Garmin's mobility workout
type); `timed sets=2 time=60s side=both "Foamroller kuit"` is a timed step with its text for
what Garmin has no exercise for. It reaches the watch under the closest Garmin exercise its
library entry names (`garmin` or `garmin_near`); without one the watch shows "Go", and the plan
check `watch_name` says so (#1066). A mobility workout has no lap-button pause between
stations. A core and stability session (#250) starts with `sport core`: Garmin's strength
workout type with the same flowing steps (exercises and `timed` lines, no lap-button pause).

#### `vibesynergy_workout_library`
`template_id` (omit for the catalogue), `lang` (`nl`/`en`), `params`. The workout library: run, ride, swim and strength templates (strength as a `[garmin]` block without weights; add `weight=` per exercise), relative targets only, and mobility (`mobility_hips`, `mobility_ankle`, `mobility_thoracic`, `mobility_general`: type `Yoga`, a `[garmin]` block on Garmin's mobility type, load easy, `params` `minutes`) and core and stability (`core_anti_rotation`, `core_hip_stability`, `core_runner`, `core_swimmer`: type `WeightTraining`, a `[garmin]` block starting `sport core`, load easy or moderate, `params` `minutes`; written in slot `core`, the default for a new session from a `core_*` template, so plan-versus-done treats it as core, #250) only when the knowledge-base article `workout-method` has them (#126; otherwise they are not in the catalogue and rendering one is refused). The catalogue gives id,
sport, purpose, phases, load (easy/moderate/hard), params with defaults and the easier
alternative; a template gives `name`, `type`, `text` (intervals.icu syntax), planned
`seconds`, the `params` used and `method` (`slug`, `version`, `source`, `fallback`): the
version of the workout method that built it. Put it in the plan with
`vibesynergy_plan_session_set` and the same `template_id` and `params`. Scope `read`.

**Own workouts and sport profiles** (#443). The catalogue also has `own`: the athlete's own
workouts (`id` `own:<slug>`, `sport`, `name`, `purpose`, `seconds`), and `profiles`: per sport
the fields a step can have (`time`, `distance`, `reps`, `lap`, `pace`, `heart_rate`, `power`,
`cadence`, `stroke`, `rest`, `exercise`, `weight`), read from `[profiles.<sport>]` in the
workout method. A profile is a check for you, not a gate. `template_id` `own:<slug>` returns
that workout as above (`name`, `type`, `text`, `seconds`; no `params`). An own workout is a
private knowledge-base article: write it with `vibesynergy_kb_upsert` (`layer` `private`,
`topic` `custom-workout`), a one-line purpose and a fenced `toml` block with `sport`,
`purpose` and `text` (the steps in the intervals.icu text form; a `[garmin]` block for
strength, core and mobility). It shows in Training → Workouts with the "own" mark, an update
never overwrites it, and its change has an undo. `vibesynergy_plan_session_set` takes
`template_id` `own:<slug>` like a ready workout's id (name, sport and text come from the own
workout, the session records the template id; `template_params` do not apply, and a method
change does not rebuild it). The built-in chat's "workout" function writes them with its own
chat tool `chat_workout_save` (not an MCP tool).
Its "texts" function (a name and public text for an activity) writes them with its own chat
tool `chat_texts_propose`; your own AI agent uses `vibesynergy_activity_set_texts`. The chat
also has `vibesynergy_activity_set_purpose` and `vibesynergy_activity_set_effort`, and its own
tool `chat_insight_correct`: the athlete's correction of an activity's public insight, after
which the insight run writes the line again (the chat writes no public line itself). Its own
tool `chat_equipment_form` shows the small form "What you can use" (#256) under an answer, with
what the athlete said filled in; it writes nothing, he saves it. Your own AI agent uses
`vibesynergy_plan_settings_set` with `equipment`. Its own tool `chat_app_do` does
what a button in the portal does and no MCP tool covers (`coach_runner/chat_app.py`); your own AI
agent has the tools of its role instead. Its own tool `chat_file_make` (#1014) puts a
text file or a CSV table under an answer; your own AI agent uses `files` of
`vibesynergy_chat_reply`. Its own tool `chat_chart_show` (#1046) shows a chart under an answer: it names the
metrics and the period, and the portal reads and draws the stored values. Its own tool `chat_show`
(#1046, #1049) shows a part of the app as it stands on its page: a week, a month, a day with its
workouts, activities, one activity, a night, the check-in of today, a form to add a measurement or an activity, or exercises with their drawings; for the rest it gives a button to a page. The athlete edits an own workout in Training → Workouts, which
writes a new version of the same article; the change log has an undo for each.

**Where the values live** (#142). The code holds only each template's structure (which
steps, repeats, which parameter sets a length, rendering for intervals.icu, Zwift and
Garmin). Every coaching value (cadence bands, cues, % FTP, % LTHR, HR and pace zones,
warm-up and cool-down minutes, distances, rests, exercises, names, purposes, phases, load,
the easier alternative, parameter defaults) is in the knowledge-base article
`workout-method`: one fenced `toml` block, one table per template, read each time a workout
is built. To change a value, an AI coach proposes the whole new article text with
`vibesynergy_kb_propose_change` (`kind` `article`, `target` `workout-method`); it is a
coaching fact, so it waits for the athlete, who sees it as a diff. `vibesynergy_kb_upsert`
refuses this article. Once approved, new workouts use it at once, without a code change or
deploy; planned ones change with `vibesynergy_workout_rerender`. A value the article lacks or
holds in the wrong form comes from the built-in seed (`docs/workout-method.md`, copied into
the knowledge base once by migration 0058); the lint warns `workout_value` and
`vibesynergy_explain` (`workout:<template>`) names it.

#### `vibesynergy_weather`
`days` (1–14, default 9). Daily forecast from Open-Meteo (no key; independent of
intervals.icu) at the start of the last outdoor session, rounded to about 1 km:
`temp_min_c`, `temp_max_c`, `wind_ms`, `wind_from_deg` (0 = from the north), `gust_ms`, `rain_mm`, `snow_mm`, `summary` and `flags`
(`rain` ≥ 2 mm, `snow`, `gusts` ≥ 12 m/s, `cold` minimum ≤ 2 °C). Cached for an hour, not
stored; empty without an outdoor session. Scope `read`. The coach uses it to suggest outdoor
or Zwift. The weather of a done outdoor session is on the training calendar (Garmin's, else
Open-Meteo at its start and hour).

### 3.6 Wellness and recovery

#### `vibesynergy_sleep`
- Params: period (default `last_7d`), `detail` (`summary` | `stages` | `full`), `nights`
  (specific dates).
- Returns per night: bed/wake times, duration, stages, score and sub-scores, avg HR/HRV/RR,
  SpO2, restless moments, source; period summary (averages, regularity, consistency of bed
  time, sleep debt vs your need); `full` adds hypnogram segments. A night the sleep check
  (#100) has something to say about carries `check`: `state`, `auto_state`, `override`,
  `headline`, `reasons` (sentences), `not_counted` (metric names) and `effect`.

#### `vibesynergy_recovery`
- Params: period (default `last_14d`).
- Returns daily: HRV (with status and baseline band), RHR, readiness with factors, body
  battery charge/drain, stress, respiration, plus the day's load, so recovery can be read
  against training.
- `averages_7d` (#322), for the last day of the period, not past today: `ln_hrv` (average ln
  RMSSD of the last nights, `rmssd_ms`, the athlete's own `range` over the days before and
  `position` `below`, `within` or `above`) and `sleep_duration` (`mean_s`). Each has `nights`,
  `of` and `enough`; sick days and nights the sleep check marks are left out. The window,
  minimum nights and range width come from the knowledge-base article
  `evidence-hrv-guided-training`; without them `missing_rule` names the value.
  `tools/recovery_validation.py` compares these, single nights and the vendor's scores with
  the check-in on an install's own store, read-only.

#### `vibesynergy_intraday`
- Params: `date` or a range ≤ 3 days, `channels` (hr, stress, body_battery, steps,
  respiration, spo2), `resample` (default 5 min).
- Returns aligned intraday series with activities and sleep marked as intervals.

### 3.7 Body and health

#### `vibesynergy_body`
- Params: period (default `last_90d`), `metrics` (default weight, fat %, muscle mass),
  `smoothing` (`none` | `ewma` default, shows trend weight next to raw).
- Returns: measurements (with time of day and device), smoothed trend, rate of change,
  min/max, measurement frequency. `sizes`, when measured: the latest girths (cm) per place and
  the sum of the skinfolds (mm), each with the change since the time before. Their series are the
  metrics `body.girth.*` and `body.skinfold.*`.

#### `vibesynergy_blood_pressure`
- Params: period.
- Returns: readings, morning/evening split, averages, classification per reading
  (guideline category, informational only).

### 3.8 Gear, devices, profile, context

#### `vibesynergy_gear`
- Params: none.
- Returns: the athlete's gear, how often it was used and when last. Bikes and shoes that
  only Strava's API lists are not here ([SOURCES.md](SOURCES.md), What an AI gets from Strava).
  Each item has a source-namespaced `ref` (e.g. `vs:1`); `other_sources` reports Garmin's
  own gear collection freshness only; it is not merged in. `references` cites the raw snapshots
  (`raw_item_id`, `sha256`). `activity_gear` lists Garmin gear ids used on activities, with
  no distance or model. Gear the athlete added in VibeSynergy (#114; swim gear such as a pull
  buoy, a wetsuit) has `source: "vs"`, a `vs:` ref, a `kind` (`swim`, `bike`, `shoes`,
  `other`) and no km total; `activities_seen` counts the workouts it was linked to. A session
  recorded twice adds its distance once, to one item (`query/gear_sessions.py`). In `services`
  the `last_km` of an older service can be above `total_km`; the distance since it is then 0, so
  use `share` (the part of the interval used since) and do not subtract the two.

#### `vibesynergy_strength_loads`
The weight to write per strength exercise, with where it comes from (#448). A weight is a
decision from the knowledge-base article `strength-load-method` (rule SLOAD-1), never a guess.
The tool follows its order and stops at the first step with data:
1. the same exercise recently: its heaviest set (weight, reps, the session's RPE as reps in
   reserve) converted to the target with the article's %1RM table (`source` `recent`, or
   `baseline` / `test` when the athlete gave it);
2. the same exercise longer ago: the same, minus a percentage per period (`older`,
   `reduced_percent`);
3. a related exercise: the library's `reference` × `factor`, minus a margin (`related`,
   `estimate: true`);
4. nothing usable: `weight_kg` null, `source` `basic`, `ask: "baseline_or_test"`, with `basic`
   (the basic level) and `test` (the initial test: reps, reserve, sets, rest, text and the
   line `tokens`).
- The plan fills in missing weights itself when it stores a session of the coming weeks, and
  works them out again after each done session (#963). A weight that you or the athlete wrote stays.
- Params: `exercise` (an id, name or Garmin code) with `reps` (default: those of the coming
  session that has it, else the article's) and `rir` (default: the article's); or `block` (a description with a `[garmin]` block: one load per loaded line, at
  its reps); neither: every loaded library exercise and every exercise with history. `date`
  (the session's day, default today: history counts before it), `lang`. `test` true returns
  only `test_session` (#457): the initial test as a session, its exercises from the article's
  `[test] exercises`, with a `[garmin]` `block` (ramping sets of `reps`, `rir` in reserve)
  to plan with `vibesynergy_plan_session_set`.
- Every loaded exercise has a max (1RM) its weights follow from: one the athlete gave
  (`source` `max`), the initial test (`test`; the set with reserve, converted with the same
  %1RM table) or an estimate (`estimate`: from recent sets, a related exercise or the basic
  level). The weight is max × %1RM for the reps plus reserve, rounded down to what
  the athlete's own dumbbells or plates can make (`equipment.weights` of the plan builder
  settings, #256), else to the article's
  `round_barbell_kg` on a barbell and `round_kg` for the rest. When even the lightest is too heavy the
  weight is `bw` and `why` says so.
- Returns: `loads[]` with `exercise`, `name`, `reps`, `target_rir`, `step`, `source`,
  `weight_kg`, `weight`, `tokens` (`weight=22.5kg src=recent`: write them on the exercise
  line), `from` (the lift it is based on: date, weight, reps, reserve, basis, `effort_known`,
  `reps_known`: false when only the weight is known), `why`, `estimate`, `ask`, `limits` (the
  athlete's own words of each limit on that exercise), `hold` (not above the last weight: such a
  limit, or a recovery, taper or race week); `without_load` (exercise lines of the `block` that
  take no weight); `method` (the article and whether the install's own version or the
  seed was read) and `problems`.

#### `vibesynergy_strength_baseline_set` *(scope `diary.write`)*
Store a working weight the athlete told you (`basis` `baseline`), his max (`max`: `weight_kg`
is the 1RM, `reps` 1), his initial test result (`test`) or your own estimate (`estimate`, #457:
`note` is one line why; it counts in the plan at once, never replaces real history and the
athlete confirms or corrects it under Training → Zones & thresholds → Starting weights), so
the next load starts from it (#448).
- Params: `exercise` (id, name or Garmin code), `reps`, `weight_kg` (null for bodyweight),
  `rpe` 1-10 or `rir` (one of them; without, the article's assumption), `date` (the day he
  lifted it, default today), `basis`, `note`.
- Returns: `stored` and the `suggestion` it now gives at those reps. Older entries stay as
  the record; the newest counts. Only his own numbers. Role policy: open (the athlete's own
  numbers).

#### `vibesynergy_manual_add` *(scope `diary.write`)*
Save one thing the athlete measured or did, from his own words, like the forms of the portal's
**+** button.
- Params: `kind`: `weight` (`weight_kg`), `blood_pressure` (`systolic`, `diastolic`, `pulse`
  optional), `sizes` (`sizes`: place to number, girths in cm and skinfolds in mm) or `activity`
  (`sport`, `minutes`, `distance_km` and `name` optional; only what no device recorded);
  `date` (default today, never in the future) and `time` (HH:MM).
- Returns: the entry with its `id`. In the portal's chat the answer shows what was saved, with
  Undo. Role policy: open.

#### `vibesynergy_exercises`
- Parameters: `exercise` (optional): an id (`romanian_deadlift`), a name or other name in
  Dutch or English, or a Garmin code (`SQUAT/GOBLET_SQUAT`).
- With `exercise`: that exercise's entry in the exercise library (#300) as `entry`, in Dutch
  and English: `category` (strength, core, mobility, activation), `name`, `aliases`,
  `garmin` codes, `area`, `equipment`, `summary`, `steps`, `cue`, `mistakes`, `lighter`,
  `harder`, `careful` (a coaching signal, not a ban), `kb` (rules or articles behind it),
  `loaded` (takes an external weight), `reference` and `factor` (a related exercise for a
  load estimate, #448, or null) and `pictures`: from the active picture set or, when it lacks the exercise and gaps are
  filled, the next installed set that has it; each with `src` (a portal path below `api/`),
  `alt` in Dutch and English, `credit`, `set`, `licence` and `licence_url`; empty when no
  set has it. `picture_set` names the active set (id, name, licence, licence address, credit, source, version,
  style), or is null without one. `article` names the knowledge-base article
  (`exercises-strength`, `-core`, `-mobility`, `-activation`) and whether the install's own
  version or the seed was read. An unknown exercise is an error that names the closest ones.
- Without: `library` (id, category and name of every entry) and the strength exercises
  (`category` + specific `name`) your synced Garmin sessions used, each matched against
  Garmin's own workout-editor catalog (`known: true/false`) with a readable `label`, stable
  `ref`, its library entry's id (`library`, or null), session count and first/last date seen.
  `freshness` is the Garmin activities collection. `catalog.fingerprint` identifies the
  unique catalog rows.

#### `vibesynergy_profile`
- Returns: current heart-rate and power zones and thresholds per sport, with their history
  (`valid_from` dates), so old activities can be judged against the zones of the time. The
  athlete's own details (time zone, units, sex, age) are in `vibesynergy_athlete`.

#### `vibesynergy_athlete` *(scope `read`)*
- Returns: profile (time zone, units, sex, max and resting heart rate, and `age` in whole
  years from the date of birth set under Zones & thresholds; never the date itself),
  threshold heart rate and pace, VibeSynergy's races (as in `vibesynergy_coach_state`), and the
  athlete's notes for a coach. The notes are read-only.
  The same text is `vibesynergy://athlete/notes`.

#### `vibesynergy_notes`
- Params: period, `tag`.
- Returns: your notes/annotations (illness, travel, injury, alcohol, stress, …).

#### `vibesynergy_sleep_check_set` *(scope `diary.write`)*
The user's own verdict on a night's sleep measurement (#100); it beats the automatic sleep
check.
- Params: `choice` (`incomplete`: yes, the measurement is incomplete; `ok`: no, it's right;
  `clear`: undo), `date` (the morning the night ends, default today).
- Returns: `date` and the night's `sleep_check` after the choice. Only on the user's own
  word. Garmin's record is never changed. Role policy: open (the user's diary).

#### `vibesynergy_add_note` *(scope `diary.write`)*
- Params: `text`, `date` (default today), `end` (for a span), `tags[]`, `activity_id` (a
  note on one activity).
- Notes feed back into analysis (`group_by: tag:sick`, anomaly context).

### 3.9 Power tools

#### `vibesynergy_sql` *(scope `sql`)*
Read-only SQL (SQLite dialect) over the tables that `vibesynergy_schema` documents, for
questions the other tools do not cover.
- Params: `query` (one `SELECT` statement), `limit` (default 200, at most 5 000 rows).
- Guardrails: a separate read-only connection; only `SELECT` on the documented tables (no
  writes, no `ATTACH`, no `PRAGMA`); one statement; 10 s time limit. Per-second streams are
  not reachable from here (use `vibesynergy_activity_streams`).
- Returns: `columns`, `rows`, `truncated`; when truncated, `meta.warnings` says to narrow
  the query or raise `limit`.
- Rows from Strava's API are not in any table here, and a schema name (`main.`) is refused
  ([SOURCES.md](SOURCES.md), What an AI gets from Strava).

### 3.10 Data management

#### `vibesynergy_sync_status`
- Params: `source` (optional).
- Returns per dataset: last success, last attempt, error with reason, coverage, gaps, next
  scheduled run; account/auth state.

#### `vibesynergy_linked_services`
Which outside services are linked and where to do what with each (#625). It answers from what
is stored here and calls no service.
- Params: none.
- Returns `services`: Garmin, intervals.icu and Strava, each with `linked`, `status` (`ok`,
  `sign_in_needed`, `paused` with `retry_at` when Strava asked VibeSynergy to wait,
  `not_linked`), `here`, `elsewhere` and `not_supported`.
- `here` lists VibeSynergy's own tools for the service: `allowed` for this connection,
  `missing` (`scope <name>`, `role`) when it is not.
- `elsewhere` is the MCP server of the service itself, or Slurp for Garmin; the athlete
  connects it to the agent. `not_supported` says what cannot be done, with the reason: there
  is no pass-through to a service's API.
- Never in the answer: credentials, account names or ids, addresses of this install, or the
  text of an error (`vibesynergy_sync_status` has those per dataset).

#### `vibesynergy_refresh` *(scope `sync`)*
- Params: `source` (optional), `dataset` (optional), `period` (default `today`),
  `wait` (bool, default true, up to 60 s).
- Returns: job IDs and, when waited, what changed.

#### `vibesynergy_garmin_retry` *(scope `plan.write`)*
Send a planned session to Garmin again when it did not arrive (#444). The plan does not
change and no second workout is made: delivery keys on the session, so a retry of a session
that is already in Garmin's calendar sends nothing.
- Params: `session_id` (one session), `scope` (`session`, the default, or `plan`), `job_id`
  (optional).
- `scope` `plan` without a `session_id` retries the whole plan, like **Try again** in the
  portal; use it only when the athlete asks for that. A `session_id` with `scope` `plan` is
  refused.
- Returns `status` and `job_id`: `queued` (the delivery job is waiting or running; the same
  retry is never queued twice), `delivered` (Garmin's own calendar lists the workout; this is
  not the watch having synced), `failed` with a `reason` (no steps or exercise block, not in
  the delivery window, Garmin not connected, or Garmin's own refusal) or `unverified` (the
  ledger says delivered, Garmin's calendar could not be read). A whole-plan retry also returns
  `sessions`, the per-session report of **Try again**.
- Call it again with the same `session_id` (or `scope` `plan`) and the `job_id` to see how the
  retry ended; that call sends nothing.
- Needs `plan.write`; every call is in the audit log with the session.

#### `vibesynergy_coverage`
- Params: `domain` or `metrics[]`, period (default `all`).
- Returns: month-by-month coverage matrix, so an analysis can avoid gaps.

#### `vibesynergy_data_quality`
- Params: `limit` (default 200).
- Returns: a read-only audit of how the copies of an activity are linked (Strava's API copies
  are left out): near-duplicates
  that are not linked, and groups with two activities from the same source.

### 3.11 Bug reports and feature requests *(scopes `issues`, `issues.file`)*

The `issues` scope is opt-in like `publish`: tick it on the consent page, or add it with
`vibesynergy mcp scopes <client_id> --add issues` (a token:
`vibesynergy mcp token scopes <name> --add issues`). A draft is a prefilled address that the
user submits in their own account ([REPORTING.md](REPORTING.md)).

With the second opt-in scope `issues.file`, on an install whose owner stored a GitHub token
(`vibesynergy support issue-token`), `create` and `comment` take `file=true` and file at once:
status `filed` or `posted`, with `number` and `url`. Without it they always draft. A local
caller without a grant (stdio) cannot file. One search files one issue; at most five issues and
twenty comments per 24 hours, all apps together, counted in the audit log (`issue.filed`,
`issue.commented`), and ten refusals by GitHub stop it for a day. An `@name` is not made into a
mention, nor `owner/repo#1` into a reference. When GitHub gives no clear answer the call says so
and stays counted, for it may have arrived. The token is never returned or logged.

- `vibesynergy_issue_search(query)`: possible duplicates, open and closed, and the
  `search_id` that `create` asks for (valid one hour, same connection).
- `vibesynergy_issue_list(state, label, text, limit)` and `vibesynergy_issue_get(number)`:
  existing issues, their status and comments.
- `vibesynergy_issue_create(search_id, kind, title, description, expected, steps, why,
  related, file)`: `kind` is `bug`, `feature` or `improvement`. Returns the address of the filled-in
  form (labels `bug` or `enhancement`; no priority).
- `vibesynergy_issue_comment(number, text, file)`: the checked text and the issue's address.

Every draft is screened first: e-mail addresses, tokens and passwords, IP and host names,
web addresses other than this repository's and example ones, home folder paths,
coordinates, phone numbers, account and activity ids, and recognisable health values. A held
draft returns the kinds found. The screen does not recognise every name or health detail, so
the user reads the draft before submitting. Reading needs no GitHub account: the server
fetches the public issues and matches them itself, so no words of the user go to GitHub.
Issue text is other people's writing and is marked as data, not instructions. Calls are in
the audit log.

The registry has 170 tools (counted in `tests/test_mcp.py`). `tests/test_mcp_docs.py` checks
that each of them is named in this document and that this document names no
`vibesynergy_*` tool that does not exist, apart from the removed and not-built ones listed
under "Implementation status". Each description is written for an LLM: one line of purpose, when to use it,
when to use a different tool instead.

---

## 4. Resources

| URI | Content |
|---|---|
| `vibesynergy://metrics` | full metric catalogue |
| `vibesynergy://schema` | SQL views documentation |
| `vibesynergy://coach/handbook` | the coach protocol ([COACH_PROTOCOL.md](COACH_PROTOCOL.md)); `vibesynergy_coach_handbook` adds the live KB index |
| `vibesynergy://guide` | "how to use VibeSynergy well" for AI clients: tool choice, pitfalls, units |
| `vibesynergy://athlete/notes` | The athlete's notes for a coach (read-only; `vibesynergy_athlete` returns the same text) |

These five are the resources the server registers. Not built: the design's
`vibesynergy://overview`, `vibesynergy://day/{date}`, `vibesynergy://activity/{id}`,
`vibesynergy://week/{iso_week}` and `vibesynergy://profile` (the tools of the same name give
that data), resource templates, and argument completion (`completion/complete`) for metric
IDs, sports, gear, tags, dates and activity IDs.

---

## 5. Prompts

| Prompt | Args | What it does |
|---|---|---|
| `daily_check_in` | date | today's readiness, sleep, recovery vs baseline, planned session, advice to adjust |
| `weekly_review` | week | volume, intensity distribution, load and form, sleep/recovery, highlights, next week focus |
| `activity_review` | activity id | execution vs plan, intervals, pacing, HR drift, comparison with similar sessions |
| `trend_investigation` | metric, period | trend, change points, drivers (correlates), caveats |
| `race_readiness` | race date, sport, distance | form trajectory, taper check, predictions, bests |
| `body_composition_review` | period | trend weight, composition, energy balance |
| `sleep_review` | period | quality, regularity, relation with training and stress |
| `data_health` | none | sync state, gaps, what to fix |

Prompts only orchestrate the tools; they add no hidden logic.

---

## 6. Profiles, scopes and safety

- **Profiles** (not built; every client is offered every tool and the scopes decide what
  it may call). The design, config per client or via a URL parameter: `core` (viewing: overview, day,
  period, calendar, activities, activity, sleep, recovery, body, training_load, bests,
  sync_status; ~14 tools), `analysis` (core + series, stats, trend, compare, correlate,
  distribution, baselines, anomalies, streams, activity_analyze, intervals, sql, result),
  `full` (everything). Small or local models get `core`; frontier models get `full`.
- **Scopes** (OAuth, implemented): `read`, `read.expert`, `diary.write`, `coach.write`,
  `plan.propose`, `plan.write`, `sync`, `publish`, `sql`, `media.read`, `media.write`. See the implementation status above. The
  per-domain exclusions in this design (`-location`, `-ecg`, `-menstrual`) are not built.
- **Annotations**: `readOnlyHint` on read tools; `openWorldHint` on `vibesynergy_refresh`,
  `vibesynergy_activity_publish` and `vibesynergy_activity_unpublish`; `destructiveHint` on
  `vibesynergy_edit_note`.
- **Audit**: every call logged with client id, author, tool, scope, target, outcome and
  duration. Settings → Sharing → Coach apps → Activity shows that log and can revoke the app.
- **In-process caller**: the API coach runner ([COACH_RUNNER.md](COACH_RUNNER.md))
  builds this same server and calls its tools directly (`MCPServer.call_tool`), not over
  HTTP. It runs as client `coach-runner` (author `client:coach-runner`, label "AI coach
  (API)") with the scopes `read`, `coach.write` and `plan.write`, and offers the model only
  the tools those scopes allow (`build_server` records each tool's scope in
  `server.vibesynergy_tool_scopes`); `vibesynergy_refresh` and `vibesynergy_sql` are never offered.
  Scope checks and the audit log apply as for any app.
- **Medical framing**: the body and blood-pressure tools include a short "informational, not a diagnosis" note
  in `meta.warnings` when classification is returned.

---

## 7. Behaviour details that make it pleasant to use

- **Defaults answer the common question.** `vibesynergy_day()` with no args = today;
  `vibesynergy_sleep()` = last 7 nights; `vibesynergy_activities()` = last 20.
- **Helpful errors**: unknown metric → closest matches; empty result → why (no data, filter
  too narrow, sync failing) and what to try.
- **Consistency**: the same number is identical across tools (single query layer, the same
  best-source rules), so an AI never sees conflicting values between `day` and `series`.
- **Freshness awareness**: if the requested period touches data older than the source's
  expected sync interval, `meta.warnings` says so and suggests `vibesynergy_refresh`.
- **Portal deep links** in every response, so a human can switch to the visual view.
- **Deterministic** output ordering and rounding (per-unit precision table), so repeated
  analyses are comparable.

---

## 8. Implementation notes

- Built with the official MCP Python SDK (FastMCP), protocol ≥ `2025-06-18`: structured
  output and tool annotations. Resource templates, completion and cursor pagination are not
  built.
- Transports: stdio (`vibesynergy mcp`) and streamable HTTP (`/mcp`) with OAuth 2.1
  (authorization server metadata, dynamic client registration, PKCE).
- Tool handlers are thin: parse params → call `vibesynergy.query` → shape the envelope. All
  logic lives in the query layer and is unit-tested there; the portal's REST API calls the
  same functions.
- Contract tests: golden JSON snapshots per tool on a fixture dataset; an "LLM usability"
  eval set (natural-language questions → expected tool choices and answers) run against
  at least two models of different providers when tools or descriptions change.

`vibesynergy_activity_assessment(id)` reads the coach feed: `assessment` is the newest
`activity_assessment` entry written with `vibesynergy_coach_write` about this activity (its
`activity_id`, or an activity in `evidence_refs`, resolves to the same merged activity),
`decision_log` lists all of them newest first, and `state` is `ready` or `missing`
(`source: coach_feed`). Internal (model-run) assessments are retired, so
`coaching_state.reason` stays `retired`. The read does not call a model, queue work, or
store anything.

`vibesynergy_daily_coaching(date="today")` reads coach entries (the coach feed) and the fixed
safety rules for that local day. Morning, evening, weekly and block views come from those
entries. `weekly_previous` is last week's coach note when this week has none yet. Reading
never runs a model or queues work. The portal does not request an internal review.

Each kind includes `display` (`mode`, `target_date`, `archive`, `safety_text`) for how to
render the review (current vs archive, advice vs safety-only fixed copy). `advice.current`
only means the saved row matches today's input snapshot on the **review day**; it does not
replace `display.archive` (evening advice targets the next calendar day) or `display.mode`
(flag/refuse must show `safety_text`, not model fields).

`vibesynergy_activity_annotation_preview(id, language="en")` returns a read-only statistics
block (English or Dutch) from the activity's Garmin numbers. It does not need a saved
assessment, publish, modify descriptions, or call a provider. Without those numbers the
preview is blocked. Private coach, diary, recovery, calendar and goal text is excluded.
Quote and weather are off in this preview.

`vibesynergy_activity_publication_preview(id, destination, language="en")` reads the selected
provider description and returns the exact composed text with `preview_version`. For `strava`
the text already there, and a block with figures that come from Strava, are not in the answer;
`not_shown` says so. The
section has a fixed frame: it opens with `<*VibeSynergy*>` and ends with an empty line and the
closing line `<* https://vibesynergy.nl - Your data, your health, your potential. *>`; the frame is
not a setting and the preview shows it. A section published with the previous frame (`[/*]` ...
`*/]`) is recognised and replaced in place, never duplicated.
`vibesynergy_activity_publish(id, destination, preview_version, language="en")` writes once on
explicit request and returns `verified` only after provider read-back. Destinations are
`garmin` and `strava`. A changed preview, unknown marker or uncertain previous write blocks
publication. When the destination is one of the places under Settings → Publishing and sync
→ *Publish to* (`[publication] targets`, both by default), the same section then goes to the
other one too, through the same guarded path; the result's `others` says how that went
(`published`, `unchanged`, `waiting` or `failed`; a failure never undoes the first write).
Only VibeSynergy's section is written there: the name and the public text are the text
sync's (#175).
`vibesynergy_activity_unpublish(id, destination, preview_version, language="en")` removes
only the checked VibeSynergy section after an explicit call and verifies provider read-back,
and removes it from the other platform too where VibeSynergy put it (`others`). The workout is
then "only me": no automatic run publishes or updates it on any platform until it is published
again with `vibesynergy_activity_publish` or the Publish tick. A refused call that leaves the
section verified in place changes nothing.

A write that gets no answer (the provider is down) stays `pending`. The automatic run finishes
it with growing gaps and at most five tries: an update or a copy to the other platform always,
a first publication when new workouts are public. It uses the insight and figures of that
moment. A description changed outside VibeSynergy meanwhile is left for review.

VibeSynergy does not write activity descriptions to intervals.icu (#114, #160):
intervals.icu passes a description on to the linked Strava activity, where it would replace
the athlete's own Strava text. intervals.icu reads activities from its own import; a
`[publication] icu_description_enabled` setting is ignored, and blocks already there stay as
they are. An activity with only a Strava copy is
published automatically 30 minutes after it ended when no Garmin copy came; the same block
(same label) then carries what Strava has (Relative Effort, work in kJ, temperature, and
RPE/feel from VibeSynergy or Garmin when there are any). A Garmin copy without Garmin figures (an
indoor app such as MyWhoosh uploads the ride to Garmin Connect without a training effect)
takes Strava's figures the same way, and with figures from neither the block holds the
activity's own time, distance, average heart rate and power: missing figures are no reason
not to publish.
