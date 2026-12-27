# VibeSynergy

**Your data, your health, your potential.**

A MegaVibe product, designed by Robert Vartanov.

VibeSynergy is your own health and training archive with an AI coach, on your own machine.
It brings your workouts, sleep, recovery and body measurements together in one place, builds
your season plan and puts every workout on your watch. Coaching is a central part: an AI
coach gives daily advice, reviews your training and keeps your plan in step with what
happens. It runs inside VibeSynergy on your own API key, or you connect an AI app of your
choice through the standard MCP server. VibeSynergy works without AI (archive, portal and
plan builder), but using it with an AI coach is recommended.

## What you get

- **One archive from all your sources.** Garmin, Withings, Strava, intervals.icu, CalDAV
  calendars, RunSynergy and FIT, GPX and TCX files, with years of history from a Garmin or
  Strava account export. Every session shows once, with the best source per measurement.
- **A portal for every day.** Five homes: Today, Plan, Training, Health and Coach. Today has
  your advice, recovery, form and the days ahead. Health has HRV against your own normal
  band, sleep with an automatic check for badly recorded nights, body, complaints and a
  diary. Training has fitness, fatigue and form zones, race predictions from 5 km to 50 km,
  best efforts and time in zones. On a phone the homes sit in a bar at the bottom.
- **A plan builder for your whole season.** Give it your races (A, B or C), your hours,
  rhythm, rest days and preferred days. It builds every week up to your goal race: phases,
  recovery weeks, taper, tests, strength, mobility, core and your fixed moments, such as a
  weekly group run. It starts from what you actually trained lately, handles triathlon and
  mixed-sport seasons, and shows a preview before any change of yours is carried out.
- **Training methods to choose from.** Friel, polarised, pyramidal, 80/20, the Norwegian
  method, MAF (low heart rate), block and reverse periodisation, Daniels, Lydiard,
  Pfitzinger, Hansons, Coggan for cycling, CSS for swimming, and a stay-fit method for
  training without a goal race. The builder offers the ones that fit your sport and distance; each has a card with how it is applied, its pros and
  cons, who it suits and its sources. The method shapes the phases, hard days and workouts.
- **A workout library from your method.** Run, ride, swim, strength, Pilates, mobility and
  core workouts. Every coaching value (zones, % FTP, cadence, cues, drills, exercises) comes
  from the knowledge base, not from code. Every workout is complete on its own: each drill
  and step written out with its cue, and the gear it needs on the first line.
- **On your watch, complete.** Plan workouts go to Garmin with all their steps: a pool swim
  as Garmin's own swim workout, strength, core and mobility as exercise steps, a triathlon
  as one multisport workout. The Week page shows whether everything arrived. intervals.icu
  gets a mirror of the plan (so indoor rides reach Zwift), and your calendar gets a copy by
  CalDAV or an iCal subscription.
- **Thresholds and zones from your tests.** A planned test or a race proposes FTP, CSS,
  threshold heart rate, threshold pace or max heart rate. Take them over on Zones &
  thresholds and set them in Garmin and intervals.icu in one go, with the history of each
  value and the test it came from.
- **An AI coach that follows your day.** Advice every morning, updated when new sleep, a
  check-in, a workout or pain comes in; evening and week reviews, race briefs and a test
  evaluation. A choice of yours, such as a new race, revises the season at
  once, with one undo and room for your comment. After a complaint, missed training or poor
  recovery your plan stays as it is: the AI coach proposes and you decide. Chat with it from any page: what you ask it to change is done at once,
  with an undo. With full AI mode (off by default) it also starts the conversation and adjusts
  your plan by itself, except while a complaint is open: then it proposes. It can never make illness or serious pain milder than the fixed safety rules.
- **A knowledge base you can read and correct.** The methods, workout values and coaching
  rules are articles in the Knowledge base (More menu): shipped ones are read-only, you add notes
  and custom articles of your own. Every change shows what changed and why,
  with an undo; changes without a basis wait for your approval.
- **Any AI app over MCP.** 171 tools to read your data, write notes and coach entries and
  work on your plan. You choose per app what it may do (scopes) and its role: your own
  agent, the primary AI coach or an advisory one for a second opinion. Per app you can also
  let it carry out a plan change you agreed to in the chat, with an undo.
- **Workouts worth sharing.** The AI coach writes each workout's insight and a short name. One
  tick publishes a block with the figures, the weather and an optional quote to Strava and
  Garmin, below your own text. Names, texts and gear can stay the same everywhere; your
  private text is never published. Every published text ends with a link to VibeSynergy and
  its slogan; that line is always on and cannot be switched off. Photos and videos stay with
  the workout.
- **Your machine, your data.** It runs on your own computer, as a container or with `uv`.
  Your data stays in your data folder and never leaves it unless you connect a service
  yourself. Tokens are stored encrypted; sign-in has an optional second step, or a passkey (Face ID, fingerprint or the device's PIN). The portal is
  in Dutch and English.

## Planned

What is being worked on or considered next. These are plans, not promises: none of it is
live yet, and there are no dates.

- **Training:** an exercise library that explains every strength, core and mobility exercise
  with pictures ([#300](https://github.com/rvartanov/vibesynergy/issues/300)); route planning
  from planned workouts with GPX export ([#315](https://github.com/rvartanov/vibesynergy/issues/315));
  a "stay fit" method without a goal race ([#287](https://github.com/rvartanov/vibesynergy/issues/287));
  more methods, such as time-crunched long distance and ultra running ([#286](https://github.com/rvartanov/vibesynergy/issues/286));
  workouts built around the gear you have ([#256](https://github.com/rvartanov/vibesynergy/issues/256)).
- **Health:** VibeSynergy's own analysis of sleep and recovery from the raw data
  ([#322](https://github.com/rvartanov/vibesynergy/issues/322)); other body
  measurements ([#219](https://github.com/rvartanov/vibesynergy/issues/219)).
- **AI coach and apps:** more chats beside the main one, and forms you fill in by talking
  ([#382](https://github.com/rvartanov/vibesynergy/issues/382));
  AI apps carrying out plan changes you agreed to ([#319](https://github.com/rvartanov/vibesynergy/issues/319));
  connecting an AI app with your normal portal sign-in, without a separate passphrase ([#298](https://github.com/rvartanov/vibesynergy/issues/298)).
- **Portal:** a new layout from the UI review ([#247](https://github.com/rvartanov/vibesynergy/issues/247));
  clearer alerts that say when something is resolved ([#224](https://github.com/rvartanov/vibesynergy/issues/224));
  written help ([#226](https://github.com/rvartanov/vibesynergy/issues/226)); everything in
  the language you chose ([#273](https://github.com/rvartanov/vibesynergy/issues/273)).

All open plans and known problems: [the issue list](https://github.com/rvartanov/vibesynergy/issues).

## More

- Sources and what each one collects: [docs/SOURCES.md](docs/SOURCES.md)
- The MCP interface for AI apps: [docs/MCP.md](docs/MCP.md)
- The AI coach: [docs/AI_HARNESS.md](docs/AI_HARNESS.md), [docs/COACH_RUNNER.md](docs/COACH_RUNNER.md),
  [comparison of models](docs/MODEL_COMPARISON.md)
- Running it as a service: [deploy/README.md](deploy/README.md)
- Map of the code: [docs/OVERVIEW.md](docs/OVERVIEW.md)
- Everything it does: [docs/FEATURES.md](docs/FEATURES.md); what changed: [CHANGELOG.md](CHANGELOG.md)
- Reporting a bug or asking for a feature: [docs/REPORTING.md](docs/REPORTING.md)

Status: beta (`0.1.0-beta.0.…`). Expect changes between versions; the current version and what changed are in [CHANGELOG.md](CHANGELOG.md).

## Install

**[INSTALL.md](INSTALL.md)** has every way, step by step, for people and for AI assistants.
In short:

- **Windows, macOS, Linux, with Docker**: save [compose.yaml](compose.yaml), put your email
  address in it, `docker compose up -d`, and open the login link from
  `docker compose logs vibesynergy`.
- **macOS, Linux, with [uv](https://docs.astral.sh/uv/)** (Python 3.12+):

  ```bash
  uv tool install git+https://github.com/rvartanov/vibesynergy
  vibesynergy init --email you@example.com   # prints your one-time login link
  vibesynergy serve                          # the portal on http://127.0.0.1:8447
  ```

  Workout videos need [ffmpeg](https://ffmpeg.org/) (`brew install ffmpeg`,
  `apt install ffmpeg`); without it everything else works, photos included. A video upload
  (at most 500 MB, 1 GB per upload) needs about 2.5 GB free in the temporary folder for a
  moment.

Open the link, choose a password, and optionally a second step (an authenticator app, a code
by mail, or both). To look around without any account: `vibesynergy init --demo` and
`vibesynergy sync demo` (synthetic runs and rides with heart rate, pace and a route, plus
sleep, HRV and weight).
Updating: `vibesynergy update` (`--rev <commit|tag>` for a specific revision) or **Update now** in Settings → System (container:
`docker compose pull && docker compose up -d`).

## Connect your accounts

Connect Garmin, Strava, intervals.icu, CalDAV calendars and RunSynergy in the portal under
**Settings → Sources**. Garmin asks for your email, password and, if Garmin wants one, the
sign-in code; the password is not saved. VibeSynergy only stores tokens, and stores them
encrypted. Withings is connected from the command line: `vibesynergy auth withings` (see
[docs/SOURCES.md](docs/SOURCES.md#withings-withings)).

History and files:

```bash
vibesynergy backfill garmin --start 2020-01-01    # Garmin history, month by month
vibesynergy import garmin-export <export.zip>     # a Garmin account export
vibesynergy import strava-export <export.zip>     # a Strava account archive
vibesynergy import files <folder>                 # FIT, GPX or TCX files
```

The Garmin and Strava exports can also be uploaded under Settings → Sources → Garmin →
Garmin history and Settings → Sources → Strava → Strava history. See
[docs/SOURCES.md](docs/SOURCES.md) for each source.

## Connect an AI app

Any MCP client (Claude, ChatGPT, a local model, …) connects in the portal under
**Settings → Sharing → Coach apps**. Give the app the MCP address and approve it on the
consent page by logging in with your portal account (already logged in to the portal in that
browser: you only confirm). Without a portal account you set a passphrase there instead. You choose per app what it may do: `read`, `read.expert`, `diary.write`,
`coach.write`, `plan.propose`, `plan.write`, `sync`, `publish`, `sql`, `media.read` and `media.write`. Writing to
your plan, publishing, free-form queries and reading or adding your photos and videos stay off unless
you turn them on.

Personal access tokens are made on the same page and always expire (30, 90 or 365 days).

## The AI coach

The AI coach runs inside VibeSynergy on your own API key (Anthropic (Claude), OpenAI,
Google (Gemini), xAI (Grok), OpenRouter, any other OpenAI-compatible API or a local server; OpenAI and OpenRouter also take a
sign-in with your account). It is off until you switch it on in **Settings → AI coach**;
switching it on is recommended, because the daily advice, the reviews and the plan
adjustments come from it. You choose the models yourself, from your provider's own list
(the screen suggests one); VibeSynergy names none by default. Each task (morning advice,
week review, race brief, and more) has its own switch, schedule, model and thinking level. What you choose or ask for yourself applies at once
and can be undone in one go (Plan → Build a plan, below the form). New thresholds, and changes without a basis,
wait for your approval. The button with the speech bubble at the top of every page opens a
chat with the AI coach. See [docs/AI_HARNESS.md](docs/AI_HARNESS.md).

## Dates and times

Dates, times, numbers and units follow one region choice under Settings → System →
Localisation (#436): by default (Netherlands) dates are day-month-year (`dd-mm-yyyy`), clock
times on 24 hours, a decimal comma, km, m, °C, km/h and kg; the United States get
`mm/dd/yyyy`, a 12-hour clock, weeks from Sunday, miles, feet, °F, mph and pounds. Each part
can also be set on its own. Times are in the time zone from `[user] timezone`. The portal is in
Dutch or English. AI apps always get SI values (°C, m/s) over MCP.

## Development

```bash
uv sync
uv run ruff check . && uv run ruff format --check .
uv run basedpyright
uv run pytest -n 4
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for the conventions. Tests use synthetic data only;
never commit real exports, FIT files or tokens.

## About and licence

VibeSynergy is a MegaVibe product, designed by Robert Vartanov.

MIT, see [LICENSE](LICENSE). Third-party code and assets: [THIRD_PARTY.md](THIRD_PARTY.md).
Logo and icons: [brand/](brand/README.md).
