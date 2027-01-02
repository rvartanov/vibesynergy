# Contributing

Coding agents: the short version of these rules is [AGENTS.md](AGENTS.md). A security problem
is reported privately, see [SECURITY.md](SECURITY.md).

## Checks before a pull request

```bash
uv run ruff check . && uv run ruff format --check .
uv run basedpyright          # scope in pyproject.toml, against .basedpyright/baseline.json
uv run --with vulture==2.16 vulture   # dead code; known names in tools/vulture_whitelist.py
uv run pytest -n 4
```

A change to `uv.lock` also refreshes `docs/constraints.txt`, the pinned runtime set the wheel
carries and `vibesynergy update` installs with (`uv export --frozen --no-dev --no-emit-project
--no-hashes --no-header --no-annotate > docs/constraints.txt`); `tests/test_dependency_set.py`
fails when it is stale, and CI compares an install of the built wheel and the container image
with it (`tools/lock_parity.py`).

`tests/test_privacy_leaks.py` pushes synthetic marker values through the access log, the update
report and `deploy.json`, and checks backup file permissions and cleanup of an aborted backup.
New code that writes a log line, report or recovery file adds its case there. The privacy
workflow says in its run summary when it was skipped (no pattern secret), so a green job is not
read as a passed check.

Runtime content (the coach protocol, the workout method, `docs/kb`, `docs/coach-prompts`,
`docs/plan-methods`; the list is `force-include` in `pyproject.toml`) is checked like code even
when only Markdown changes: it starts CI, the container build and, for the plan builder's
input, the plan audit. `tests/test_runtime_content.py` keeps the workflow path filters, the
Dockerfile and `.dockerignore` equal to that list; CI compares the built wheel and the image
with the repository (`tools/runtime_content.py`). A new runtime folder goes into
`force-include`, the Dockerfile, `.dockerignore` and those path filters in one change.

Type-check scope: `[tool.basedpyright] include` in `pyproject.toml` is the whole package
`src/vibesynergy`. The baseline may only shrink: fixing a report and refreshing the baseline (`uv run
basedpyright --writebaseline`) is welcome; a new report in a checked module fails CI. Resolve
reports per function, starting with the provider boundaries in `coach_runner/` and the error
paths in `sources/`.

Portal changes also run the browser tests (they skip without Playwright or Chrome; set
`VIBESYNERGY_A11Y_REQUIRED=1` to make that a failure, as CI does). These are the browser
steps of `.github/workflows/ci.yml`, one command per step:

```bash
VIBESYNERGY_A11Y_REQUIRED=1 uv run --with playwright pytest -n 4 tests/test_portal_a11y.py tests/test_calendar_settings_a11y.py tests/test_coach_runner_a11y.py tests/test_login_a11y.py tests/test_bug_report_a11y.py tests/test_brand_pages.py tests/test_future_day_a11y.py tests/test_workout_page_a11y.py tests/test_read_workout_a11y.py tests/test_today_next_a11y.py tests/test_ready_week_a11y.py tests/test_workout_gear_a11y.py tests/test_workout_media_a11y.py tests/test_workout_media_edit_a11y.py tests/test_season_view_a11y.py tests/test_ical_feed_a11y.py tests/test_plan_preview_a11y.py tests/test_fixed_moments_a11y.py tests/test_recent_start_a11y.py tests/test_inbox_when_a11y.py tests/test_method_cards_a11y.py tests/test_race_blocks_a11y.py tests/test_unsaved_forms_a11y.py tests/test_builder_preferences_a11y.py tests/test_builder_choices_a11y.py tests/test_ready_plans_a11y.py tests/test_plan_wizard_browser.py tests/test_plan_one_form_browser.py tests/test_revision_progress_a11y.py tests/test_portal_nav_a11y.py tests/test_plan_home_a11y.py tests/test_plan_hours_line_a11y.py tests/test_calendar_item_sheet_browser.py tests/test_calendar_sport_browser.py tests/test_training_home_a11y.py tests/test_workout_library_a11y.py tests/test_workout_editor_a11y.py tests/test_health_home_a11y.py tests/test_limits_a11y.py tests/test_kb_wiki_browser.py tests/test_oauth_signin_browser.py tests/test_signin_device_browser.py tests/test_ai_providers_browser.py tests/test_runsynergy_mcp_a11y.py tests/test_coach_profile_browser.py tests/test_coach_settings_browser.py tests/test_send_missing_a11y.py tests/test_media_rights_browser.py -q
VIBESYNERGY_A11Y_REQUIRED=1 uv run --with playwright pytest -n 4 tests/test_language_appearance.py tests/test_portal_polish.py tests/test_date_format_browser.py -q
VIBESYNERGY_A11Y_REQUIRED=1 uv run --with playwright pytest -n 4 tests/test_dashboard_phone.py tests/test_phone_bottom_bar.py tests/test_alert_click_dismiss.py tests/test_notices_in_sync_browser.py tests/test_chart_fit_browser.py tests/test_chart_ranges_browser.py tests/test_first_load_browser.py tests/test_period_picker_browser.py tests/test_updated_time_and_push_tap_browser.py tests/test_accordion_phone.py tests/test_compact_toggle_browser.py tests/test_chat_overlay_browser.py tests/test_session_chat_browser.py tests/test_activity_chat_browser.py tests/test_chat_equipment_browser.py tests/test_chat_chart_browser.py tests/test_chat_exercises_browser.py tests/test_chat_parts_browser.py tests/test_ai_frame_browser.py tests/test_coach_screen_browser.py tests/test_texts_chat_browser.py tests/test_after_chat_browser.py tests/test_chat_publish_browser.py tests/test_diary_chat_browser.py tests/test_race_chat_browser.py tests/test_week_chat_browser.py tests/test_threshold_chat_browser.py tests/test_zones_use_this_browser.py tests/test_effort_chips_browser.py tests/test_plan_chat_browser.py tests/test_chat_intro_browser.py tests/test_exercise_info_browser.py tests/test_exercise_pictures_browser.py tests/test_standing_agreements_portal.py tests/test_plan_panel.py tests/test_strength_baseline_browser.py tests/test_chat_sessions_browser.py tests/test_chat_changes_browser.py tests/test_speech_browser.py tests/test_chat_files_browser.py tests/test_plan_form_browser.py tests/test_calendar_overview_browser.py tests/test_calendar_bars_browser.py tests/test_bars_distance_browser.py tests/test_localisation_browser.py tests/test_watch_steps_browser.py tests/test_week_view_browser.py tests/test_today_ahead_browser.py tests/test_calendar_phone_browser.py tests/test_activities_phone_browser.py tests/test_day_view_browser.py tests/test_diary_day_numbers_browser.py tests/test_diary_parts_browser.py tests/test_activities_feed_browser.py tests/test_progress_tab_browser.py tests/test_calendar_picker_navigates_browser.py tests/test_header_notice_nav_browser.py tests/test_season_chart_browser.py tests/test_activity_efforts_browser.py -q
VIBESYNERGY_A11Y_REQUIRED=1 uv run --with playwright pytest -n 4 tests/test_settings_tabs.py tests/test_start_page_browser.py tests/test_portal_quicklog.py tests/test_today_say_browser.py tests/test_injury_tiles_browser.py tests/test_quick_add_browser.py tests/test_quick_add_say_browser.py tests/test_diary_say_browser.py tests/test_diary_delete_target_a11y.py tests/test_share_address_browser.py tests/test_address_notice_browser.py tests/test_passkey_browser.py tests/test_openid_browser.py tests/test_mfa_enable_browser.py tests/test_mfa_methods_browser.py tests/test_draft_retention_browser.py tests/test_lab_results_a11y.py tests/test_body_sizes_browser.py tests/test_session_route_browser.py tests/test_login_again_dialogs_browser.py -q
VIBESYNERGY_A11Y_REQUIRED=1 uv run --with playwright --with radicale pytest tests/test_caldav_radicale_e2e.py -q
```

CI runs every browser test file, and `tests/test_browser_tests_in_ci.py` fails when one is
missing from `.github/workflows/ci.yml` or from the commands above. They share
`tests/browser_helpers.py`: Chrome, axe-core (cached under `~/.cache/vibesynergy-tests`) and
throwaway servers on ports picked while the test runs, so two test runs can go side by side.

For hash navigation, wait for `#view.dataset.renderedRoute === location.hash` before
walking the new page's controls. The router publishes the full route after the page render
and state restoration finish. A heading can still belong to the previous view, and
`networkidle` does not reset on hash-only navigation. Use `layout_settled` before layout
measurements, rather than a fixed sleep.

Then the JavaScript checks: `node --check` on every module, `node --test tests/*.test.mjs`,
`node tools/check_*.mjs` and `uv run python docs/design/check_design.py`. CI runs all of
these (`check_zone_presentation.mjs` and `check_dashboard_refresh.mjs` inside `pytest`, the
other checks as their own steps). Docs-only
changes: check links and `git diff --check`.

A change to the plan builder (`query/plan_builder.py`, `plan_methods.py`, the workout library
or method) or to a method article in `docs/plan-methods` runs the builder audit (#290). Its
fast set is `tests/test_plan_audit.py` (part of `pytest`); `KNOWN_FAILURES` there lists what
fails today, strictly: a new failure fails the test, and so does a known one that is fixed
(the test prints the lines to paste). Its revision checks also run the plan checks on the stored season and the replan tool (`plan_replan`: preview, apply from a day, undo, apply again). On a machine with a knowledge base:

```bash
vibesynergy plan audit                 # fast set, installed KB (read-only), readable report
vibesynergy plan audit --full --json   # the seeded larger sample, as JSON
vibesynergy plan audit --method polarised --no-revisions
vibesynergy plan audit --json > /tmp/before.json   # on main
vibesynergy plan audit --against /tmp/before.json  # on your branch: resolved, worse, new
```

Put the `--against` overview (resolved cases first) in the pull request description. The
weekly full run (`tests/test_plan_audit_full.py`) keeps per method and invariant the number
of failing cases and how many of them fail as an error; it fails when either grows.

Plan templates are on by default. CI runs the tests of the plan with them off too
(`VIBESYNERGY_PLAN_TEMPLATES=0`, job `test-templates-off`, in two parts). The Plan audit workflow can also be
started by hand, with plan templates on or, without `templates`, off: `what: audit` is the full audit, `what: suite` the whole test suite with the browser
tests, `what: browser` the browser tests alone, and `what: seasons` lives through a season for
every goal and method that has a plan template (`tests/test_templates_switch_on.py`) and keeps
what the athletes saw as an artifact.

Small pull requests, one theme each; say in the description which checks you ran.

A review bot's findings are answered before the merge: fix it and name the commit in the
finding's thread, or say there why it is no defect. The check `review-findings`
(`tools/check_review_findings.py`) stays red while a finding has no answer from a collaborator
and is not resolved. An answer updates it at once; resolving alone does with the next push or
answer. A cancelled `look` job was replaced by a newer one; only `review-findings` counts. On
a pull request from a fork there is no `review-findings`: the newest `look` job says it, and an
older red one may stay. Wait for a review you asked for before you merge.

## Conventions

- The portal and the MCP server go through `src/vibesynergy/query` only. Do not add another
  health store, coach or scheduler next to the existing ones.
- Every database change is an Alembic migration that also updates `store/schema.py` (a test
  compares them) and the revision pinned in `tests/test_cli.py`.
- Portal pages are plain ES modules without a build step; charts and maps are vendored
  (ECharts, MapLibre). The content security policy forbids `eval`.
- User-facing strings are Dutch and English through i18n (`portal/static/i18n`), never
  hard-coded. Dates, times, numbers and units go through the helpers (`vibesynergy.core.user_datetime`,
  `core/localisation.py`, `core/weather_units.py`; in the portal `js/format.js`), which follow
  the Localisation region; its default is `dd-mm-yyyy` and 24-hour times.
- A set of sibling collapsibles is one accordion (#334): `<details name="…">` (closed by
  `accordion.js`, bound on the whole page in `app.js`), each closed row with a one-line
  summary (`summarySpan`). A collapsible that is alone in its place needs no name; list it in
  `tests/test_accordion_groups.py`.
- Setting up an integration (sources, calendars, mail, webhooks) goes through the portal, not
  the shell. Credentials are stored encrypted and never sent back to the page.
- External writes (intervals.icu, Garmin, calendars) need verified ownership, retries and a
  read-back, and never touch the athlete's own entries.
- Tests use synthetic data only. Never commit real exports, FIT files, tokens or personal
  data.
- Tests never read the real date or weekday: freeze the clock (a fixed `now`, or
  monkeypatch the module's `utc_now`), so a test cannot start failing on a Monday or at a month
  or season boundary.

## Communication rule

Everything an athlete or user reads (coach advice, UI text, help, mail), in Dutch and
English alike:

1. **Advice or conclusion first:** what it means and what to do now.
2. **Plain coach language**, without technical terms or an explanation of how the system
   works.
3. **At most one short caveat**, and only if it changes the advice.
4. **Numbers turned into meaning** ("well recovered") instead of a list of values.
5. **Short.**

Evidence, versions and provenance stay internal (logs, MCP, API) or in a collapsed
"details" element.

## UI

Edits save directly; never ask for a reason for a change. UI work follows Nielsen Norman
Group's usability heuristics and WCAG 2.2 AA, with design tokens from
`portal/static/css/design-tokens.css` (see `docs/design/README.md`). Before merging, run an
axe check and a keyboard-only pass. A UI pull request lists the guidelines it applied and
any deviation with its reason.

## Product and UX decisions

Decisions the maintainer has made once; they apply to every screen and flow.

- **Design before building.** A new screen, tile or substantial change starts as a short
  design: purpose, what shows by default, what is behind a tap, which items appear and why,
  where it lives. The maintainer approves it before the build. Small changes inside an
  approved design are decided by the author (still designed first). A UI pull request
  carries before and after screenshots at phone width, and the built screen is reviewed
  against the design.
- **Ask little.** Work out what the system can (placement, frequency) from the method and the
  person. Where it makes sense "none" is a valid choice (no race). Ask positively ("On which
  days do you train?"). Later options follow earlier answers; an option that does not fit is
  greyed with the reason (not hidden) and options are generous: available unless they truly
  do not fit.
- **Forms.** Typed fields have an explicit Save; there is no autosave while typing (a phone
  keyboard closes) and a focused field is never re-rendered. Choice buttons may save at once.
  Leaving the browser and coming back does not reload the page or lose what was open or typed.
- **Changes by the system or an AI.** Requested or well-grounded changes apply at once and
  visibly: a log entry, undo and room for a comment. For the training plan "The athlete
  decides about the plan" below says which changes are a proposal instead. The maintainer's own edits with
  consequences get a preview with apply, save as draft and cancel. The app is built for a
  person who grants access on purpose: trust the access given, add no approval queues, proposal
  gates or "are you sure" layers; exactly one confirmation for a destructive or irreversible
  act, or one that changes secrets, access or exposure. Deleting a person or account goes to a
  recoverable trash.
- **Lists and overviews.** Phone first: the most important thing of a page is on the first
  screen. Overviews stay short and at the level of principles, details on demand. Items
  filled in or checked off move down; open work stays on top. A resolved alert gets one short
  "resolved" line, none for what the user resolved themselves. Status or origin markers in
  dense views are a quiet icon with an accessible name, never a text label per item. Direct
  manipulation and scannable overviews stay where they are faster than asking the AI; the AI
  works in the background (prefills, summaries, suggestions) as well as in chat.
- **Navigation.** A page's tab row sits in the same place on every page of a section; navigation
  never jumps between pages, and the phone bottom bar never floats or scrolls with the page.
  No element may overflow sideways on a phone.
- **One place to change.** Style only through tokens and shared style files; page frame,
  navigation and repeated parts through one shared component, never copied per page; texts
  through the catalogs; dates, times and numbers through one formatter. Apply it to new work and
  when a screen is touched anyway, not as a rebuild for its own sake.
- **Dates.** Day and month always have two digits (`09-12-2026`), with the weekday in front
  where the day matters (`Wed 09-12-2026 19:30`). Other notation only as a user setting.
- **Written help.** There are no help videos; written help changes with the screen in the same
  pull request.
- **Public texts** (releases, posts) end with the product link and slogan; a release may be
  silent (version and changelog, no notice to users) only on the maintainer's word.
- **Priority.** A new issue gets its priority from its content and a logical place (next to
  related work, after what it depends on, behind work already running), not the front of the
  queue. Only the maintainer's word moves it forward; breakage in production, data loss,
  security and privacy are the exceptions.

## AI and coaching decisions

- **Two layers.** The data layer (collect, store, process, show) is mostly deterministic code,
  and may use the AI where real analysis is needed. Coaching (plan, replan, session content and
  placement, advice, coaching text) is AI-driven. Deterministic code in coaching is a tool for
  the AI (calculations, lookups, rendering, checks) and never the source of coaching output on
  its own. Do not keep growing heuristics for a judgement the AI does better.
  **Exception: the training plan.** A plan works without an AI: code assembles it from a
  template, and every coaching value in that template comes from the knowledge base. The AI is
  an extra layer that chooses between options the code has already checked, and explains.
- **The AI is helpful, not a policeman.** Safety is knowledge (knowledge base rules with their
  reasons and evidence) that the AI weighs with the person and the context: it adapts, trains
  around a complaint, explains why and says when to see a professional. A complaint never puts
  the app in a block or panic mode. Code may compute signals and check; it informs and does not
  decide or forbid. The outer edge stays: the user may deviate unless it is dangerous or
  extreme, and then the app says why.
- **A plan is whole or it is not stored.** The check before storing guards the app's own work,
  not the athlete: a plan the app builds holds what its goal asks, with no lost sessions or
  half groups, else the plan there is stays and the app says what is missing. An athlete's own
  edit is stored and its cost is named once.
- **The athlete decides about the plan.** A complaint, illness, poor recovery or poor sleep
  never changes the plan by itself: the app proposes, with the reason. A limit the athlete
  enters applies at once. More or harder training is always an offer. At most one proposal is
  open at a time, it lapses without an answer, and a no is not asked again without a new cause.
- **Every method by pace, heart rate or power.** A plan states the effort; the athlete's choice
  and equipment decide the measure it is shown in. Changing the measure never changes the plan.
  Effort by feel is always there, so a missing meter never blocks a plan. Nothing in a main
  calculation depends on one brand's data.
- **One session, same flow everywhere.** VibeSynergy is a large data source open to one
  permanent AI session through tools. A request comes with the user's preset choices; the
  session gets fixed context (athlete, method, rules, layers) and dynamic context for the
  request, and knows where to fetch more; it produces output, checks it against the request
  and the rules, and goes round again until it is met; the result is shown (preview, apply or
  draft, log, undo). The built-in coach and an external AI app over MCP are the same thing: an
  AI session on the same tools. Do not design coaching as fixed per-job pipelines where code
  decides the steps. Building, checking and storing a plan is one fixed route on purpose: every
  way to change a plan uses it.
- **Free text, quiet forms.** Wherever a request goes to the AI the user can add free text as
  context next to a few preset choices (fewer tick boxes and menus), and can reply to the
  result in text. Request fields on pages are subtle; the chat is one and the same everywhere
  (an overlay from every page), the main session is continuous, and extra sessions live on
  their own page. The chat steers back to its function kindly instead of refusing; that
  instruction lives in the knowledge base, not in code.
- **No own ceilings.** Token and length limits of our own are at most a far-away backstop. A
  result is never cut short or stored half-finished: guard against loops by behaviour
  (repeated call, no progress, repeated text), check that a result is whole and continue by
  itself, and rely on the monthly cost cap.
- **Models.** A model is chosen from a dropdown filled with the provider's current list, with
  the thinking level that model takes, never a thinking level without its model and never a
  text field with suggestions (a text field only as fallback when a provider gives no list).
  A hint may recommend a light, medium or heavy kind; it is never applied by itself.
- **Well founded.** Defaults, methods, sessions and advice rest on evidence (a knowledge base
  article with sources and grade). Only summaries with sources go into the repository, no
  copied book text. The general knowledge base and the AI working rules are product and live
  in the repository; a user's private part supplements them and never replaces the method or
  its safety knowledge.
- **Single source per fact.** Volumes and ceilings come from the method; fixed days and rest
  days live in the plan builder settings; race facts live in the race record. A personal
  exception is an extra layer.
- **Docs are neutral, durable and clean.** They describe what the product does for any user,
  in the present tense: no notes about one account or install, no dated observations, no
  open-ended work notes, no history of how something was found. Such notes belong in an
  issue.
- **Names are neutral** in code, tests, examples and docs: `person-a`, `agent-a`, `server-a`,
  "the maintainer". CI checks the added lines for names (`tools/check_names.py`) and warns when
  the source changes without the docs.
- **Sign-in.** Offer passkeys next to the existing sign-in where the app allows it; a passkey
  may replace the second step.

## Pitfalls

- Never put `--basetemp` or any temp file inside the worktree: a pushed temp file (keys, home
  paths) cannot be fully taken back from a public repository. `.tmp/` is ignored.
- Migration numbers collide when two open pull requests each add one: look at the open pull
  requests first and renumber the later one after the earlier merges.
- After a fix lands on `main`, merge `origin/main` into every open branch; re-running a failed
  check alone reuses the old merge ref.
- New Dutch texts go in a file of their own, `portal/static/i18n/nl/<number>-<word>.json`
  ([how](src/vibesynergy/portal/static/i18n/nl/README.md)); in `nl.json` open pull requests
  conflict.
- A date-dependent test fails around midnight UTC and at month and season boundaries; freeze
  the clock.
- Keep tasks bounded: one issue per branch, name the files and the approach, run only the
  tests of the touched part and let CI run the full suite. Stop a long task at about 100 turns
  and leave a 3 to 10 line handover (done, left, where). Wait for CI with one command that
  returns only the last lines, not a loop that reads whole logs.

## Bugs and ideas

Report them through the issue forms (bug report, feature request). What they need, and what
happens next: [docs/REPORTING.md](docs/REPORTING.md).

## Versions and changelog

[docs/FEATURES.md](docs/FEATURES.md) lists everything VibeSynergy does; [CHANGELOG.md](CHANGELOG.md)
says what changed, per version. Both are part of the change itself, in the same pull request.

**Versions** (#140, the model of RunSynergy): `0.1.0-beta.0.1`, `0.1.0-beta.0.2`, … At most
one release a day (#205): the first release run of a day that brings merged pull requests makes it,
and every release adds one to the last number. A next minor (`0.2.0-beta.0.1`) only when the maintainer says so; out of beta it becomes
`1.0.0`. The numbers live in `src/vibesynergy/releases.py`; `pyproject.toml` keeps a PEP 440
version for the line (`0.1.0b0`), because `0.1.0-beta.0.1` is not one. Never write a version
number or a release by hand.

In a pull request:

- **Changelog**: anything you or an AI app notice gets one line, starting with `- `, in a new
  file `changelog.d/<number>-<word>.md` ([how](changelog.d/README.md)), in plain language (what it does for you, not which file changed), with the
  pull request or issue number. Not in CHANGELOG.md itself: every other open pull request
  would then conflict and run its CI again.
- **What changed** (only for a change that noticeably changes use): one or more `Item`s at the
  end of `ITEMS` in `src/vibesynergy/releases.py`: an id (`"<number>-<word>"`), the audience
  (`"you"`, the person using the portal, or `"ai"`, AI coaches and AI apps, for MCP and
  harness changes) and a short English text by the communication rule, with its Dutch in a
  file in `portal/static/i18n/nl/` (`en.json` only holds the few texts whose English is not the
  key itself). Items for `you` show once in the "What changed" card after the update and
  then under Waiting for you → Notices; items for `ai` go into `vibesynergy_coach_handbook`
  (`what_changed`) and the MCP server information. Small fixes get no items.
- **Features**: a feature that is added, changed or removed is updated in FEATURES.md, in its
  area.
- **Docs**: a pull request that changes behaviour, commands, settings, install steps, menu
  paths, scopes or providers also updates README.md, INSTALL.md, deploy/README.md and the
  docs/ files that describe it, in the same pull request. `tests/test_docs_current.py` guards
  part of this: the `vibesynergy` commands the docs name, the tool count, menu paths written
  as "Settings → Sources" and relative links (also for docs-only pull requests, in
  `.github/workflows/docs.yml`). The rest needs a reader.
- **Internal only** (refactor, tests, CI, docs for developers): add the label `no-changelog`.

**A release** is made from GitHub’s **Actions** tab: open **Release**, choose
**Run workflow** and select `main`, or
with `gh workflow run release.yml --ref main` (`-f urgent=true` for an urgent fix). The
workflow uses the Europe/Amsterdam calendar day, commits and pushes atomically, and starts
the Container workflow on the new tag. Its summary shows the old and new version and items;
a day that already has a release succeeds without a new number. Errors fail the job.
Branch protection that rejects direct pushes requires a PR flow instead. If image dispatch
fails after the release was pushed, run `gh workflow run container.yml --ref v<version>`
for that existing tag; deployment remains a separate maintainer step.

A maintainer can also run `vibesynergy release`. Neither `vibesynergy update` nor
**Update now** makes a release; they only install a revision on a server. On a fresh clone of
`main` it puts the next number with the day's date on top of
`RELEASES` (with every item no release has yet), renames `## Unreleased` in CHANGELOG.md to
`## <version> – <dd-mm-yyyy>` under a new empty `## Unreleased`, moves the lines of the files
in `changelog.d/` under that version (by number) and removes those files, commits that as
`Release <version>`, tags it `v<version>` (the container workflow publishes it) and pushes
both. It prints `0.1.0-beta.0.3 → 0.1.0-beta.0.4` and the items. Several pull requests
merged make one release. A second run the same day makes no new number; what is merged goes
into the next day's release (`vibesynergy release --urgent` makes one anyway, for an urgent
fix). CI and the container's
main build skip the `Release <version>` commit, which only stamps the number; its tag builds
and publishes the image once. If `main` already carries a version
tag (a release run that failed after pushing), it makes no new number.
Outside an installed checkout, pass `--url https://github.com/<owner>/<repo>.git`.
The local command uses the host timezone (or `TZ`, for example `TZ=Europe/Amsterdam`);
the workflow sets `TZ` explicitly because runners use UTC. In Actions the command also
writes its result to `GITHUB_STEP_SUMMARY` and `GITHUB_OUTPUT`.
It needs the right to push to the repository.

CI fails a pull request that changes `src/`, `Dockerfile` or `deploy/` without a file
in `changelog.d/`, unless it has the `no-changelog` label. A line under `## Unreleased` in
CHANGELOG.md still counts, for pull requests opened before `changelog.d/`.
