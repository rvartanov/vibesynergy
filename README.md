# VibeSynergy

Your own health and training archive, with an AI coach. VibeSynergy collects your data from
Garmin, Withings, Strava, intervals.icu, CalDAV calendars, RunSynergy and activity files into
one local archive. You see it in a web portal, where you also build your training plan and send the
workouts to your watch.

Coaching is a central part of VibeSynergy: an AI coach gives daily advice, reviews your
training and keeps your plan in step with what happens. It runs inside VibeSynergy on your
own API key, or you connect an AI app of your choice through the standard MCP server.
VibeSynergy works without AI (archive, portal and plan builder), but using it with an AI
coach is recommended.

Everything runs on your own machine. Your data stays in your data folder and never leaves
it unless you connect a service yourself.

- Sources and what each one collects: [docs/SOURCES.md](docs/SOURCES.md)
- The MCP interface for AI apps: [docs/MCP.md](docs/MCP.md)
- The AI coach: [docs/AI_HARNESS.md](docs/AI_HARNESS.md), [docs/COACH_RUNNER.md](docs/COACH_RUNNER.md)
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

Open the link, choose a password, and optionally a second step (a code by mail or an
authenticator app). To look around without any account: `vibesynergy init --demo` and
`vibesynergy sync demo` (synthetic runs and rides with heart rate, pace and a route, plus
sleep, HRV and weight).
Updating: `vibesynergy update` or **Update now** in Settings → System (container:
`docker compose pull && docker compose up -d`).

## Connect your accounts

Connect Garmin, Strava, intervals.icu, CalDAV calendars and RunSynergy in the portal under
**Settings → Sources**. Garmin asks for your email, password and, if Garmin wants one, the
sign-in code; the password is not saved. VibeSynergy only stores tokens, and stores them
encrypted. Withings is connected from the command line: `vibesynergy auth withings` (see
[docs/SOURCES.md](docs/SOURCES.md#withings-withings)).

History and files:

```bash
vibesynergy backfill garmin --start 2015-01-01    # Garmin history, month by month
vibesynergy import garmin-export <export.zip>     # a Garmin account export
vibesynergy import strava-export <export.zip>     # a Strava account archive
vibesynergy import files <folder>                 # FIT, GPX or TCX files
```

The Garmin and Strava exports can also be uploaded under Settings → Sources → Garmin →
Garmin history and Settings → Sources → Strava → Strava history. See
[docs/SOURCES.md](docs/SOURCES.md) for each source.

## Connect an AI app

Any MCP client (Claude, ChatGPT, a local model, …) connects in the portal under
**Settings → Sharing → Coach apps**. Set a passphrase, give the app the MCP address, and approve it on
the consent page. You choose per app what it may do: `read`, `read.expert`, `diary.write`,
`coach.write`, `plan.propose`, `plan.write`, `sync`, `publish` and `sql`. Writing to your
plan, publishing and free-form queries stay off unless you turn them on.

Personal access tokens are made on the same page and always expire (30, 90 or 365 days).

## The AI coach

The AI coach runs inside VibeSynergy on your own API key (Anthropic, OpenAI, xAI or a local
server). It is off until you switch it on in **Settings → AI coach**; switching it on is
recommended, because the daily advice, the reviews and the plan adjustments come from it.
Without it the archive, the portal and the plan builder keep working. Each task (morning
advice, week review, race brief, and more) has its own switch, schedule and model. It
fills in sessions within the plan you set up. A revision of your season plan, and a change
you ask for yourself, apply at once and can be undone in one go (Plan → Season). Coaching-text
changes that rest on a source, your own data or a setting you chose also apply at once, with
an undo. New thresholds, and changes without a basis, wait for your approval. See
[docs/AI_HARNESS.md](docs/AI_HARNESS.md).

## Dates and times

Dates are shown day-month-year (`d-m-yyyy`), clock times on 24 hours, in the time zone from
`[user] timezone`. The portal is in Dutch or English. Weather and temperatures in °C or °F,
wind in km/h, m/s, knots or Beaufort: Settings → System (`[user] temperature`, `[user] wind`).
AI apps always get SI values (°C, m/s) over MCP.

## Development

```bash
uv sync
uv run ruff check . && uv run ruff format --check .
uv run basedpyright
uv run pytest -n 4
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for the conventions. Tests use synthetic data only;
never commit real exports, FIT files or tokens.

## Licence

MIT, see [LICENSE](LICENSE). Third-party code and assets: [THIRD_PARTY.md](THIRD_PARTY.md).
