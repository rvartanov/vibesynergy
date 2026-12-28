# Working rules for coding agents

These rules apply to any coding agent (and person) changing this repository. The full
version is in [CONTRIBUTING.md](CONTRIBUTING.md); where they differ, CONTRIBUTING.md wins.

## The repository is public

Nothing personal or sensitive goes into code, tests, fixtures, docs, commit messages, issues,
pull request text or comments: no health data, account or activity IDs, places, names of
people or groups, hostnames, IP addresses, ports of a real install, e-mail addresses, phone
numbers, tokens or other secrets, and no data copied from a live database. Use made-up
examples (`https://example.test`, `strava:1234567`). Tests use synthetic data only. A secret
scan runs in CI (`.github/workflows/secret-scan.yml`); do not try to get around it.

## One change, one branch, one pull request

- Work in your own git worktree on its own branch off a fresh `origin/main`; do not work in
  another change's checkout.
- One theme per pull request, small. Open it as a draft and say in the description which
  checks you ran. Merge only with every CI check green and after a review,
  and only where the maintainer allows it; deploying is a separate maintainer step.
- Answer every finding of a review bot in its thread before you merge (the fixing commit, or
  why it is no defect); the check `review-findings` holds the pull request until then.
- If `main` moves and you conflict, merge `origin/main` into your branch (no rebase) and keep
  both sides.
- Never `git add -A` blindly; read `git status` before every commit. English in code,
  commits and pull request text.

## Checks to run

```bash
uv run ruff check . && uv run ruff format --check .
uv run basedpyright                    # query/ and mcp/, against .basedpyright/baseline.json
uv run --with vulture==2.16 vulture    # dead code; known names in tools/vulture_whitelist.py
node --test tests/*.test.mjs
uv run pytest <the test files you touched>
```

Portal changes also run the browser tests listed in CONTRIBUTING.md. CI runs the full suite;
on a shared machine run only the tests your change touches and let CI do the rest. Use a
throwaway `--basetemp` outside the worktree. Give every long command a time limit.

## Conventions the code and CI enforce

- The portal and the MCP server go through `src/vibesynergy/query` only. Do not add another
  health store, coach or scheduler.
- Every database change is an Alembic migration that also updates `store/schema.py` and the
  revision pinned in `tests/test_cli.py`.
- Portal pages are plain ES modules without a build step; the content security policy forbids
  `eval`.
- User-facing strings go through i18n (`portal/static/i18n`, Dutch and English), never
  hard-coded. Dates, times, numbers and units go through the helpers (`vibesynergy.core.user_datetime`,
  `core/localisation.py`, `core/weather_units.py`; in the portal `js/format.js`), which follow
  the Localisation region; its default is `dd-mm-yyyy` and 24-hour times.
- Coaching values (cadence, cues, intensities) come from the knowledge base method, not from
  code.
- Every pull request that changes `src/`, `Dockerfile` or `deploy/` adds a file
  `changelog.d/<number>-<word>.md` with its line (not a line in `CHANGELOG.md`: every open pull
  request would conflict), or carries the `no-changelog` label. Never write a
  version number or a release by hand.
- A change in behaviour, commands, settings or install steps updates the docs that describe
  it (README.md, INSTALL.md, `docs/`, `docs/FEATURES.md`) in the same pull request;
  `tests/test_docs_current.py` guards part of it.

## Wording

Text that a user reads (UI, help, coach advice, mail) puts the advice or conclusion first, in
plain coach language, with at most one short caveat, numbers turned into meaning, and short.
Evidence and provenance stay in logs, MCP or a collapsed "details" element. Say "AI coach",
without model or provider names. UI work follows `docs/design/README.md` and WCAG 2.2 AA;
edits save directly and never ask for a reason.

## Product decisions (the maintainer's)

Details and reasons: "Product and UX decisions" in [CONTRIBUTING.md](CONTRIBUTING.md).

- Design first: a new screen or a substantial change starts as a short design (purpose, what
  shows by default, what is behind a tap, where it lives) for the maintainer's OK; small
  changes inside an approved design are your call. Check the built screen at phone width.
- Ask little: work out what the system can; "none" is a valid choice; ask positively. An
  option that does not fit is greyed with its reason, not hidden.
- Typed fields have an explicit Save; no autosave while typing, never re-render a focused
  field. Leaving the app and coming back loses nothing.
- Requested or well-grounded changes by the system or an AI apply visibly (log, undo, room
  for a comment); no approval queues and no extra "are you sure" layers. Own edits with
  consequences get a preview first.
- Dense views mark status with a quiet icon plus an accessible name, not a text label.
- One place to change: tokens, shared components, i18n catalogs, one formatter. Dates always
  `dd-mm-yyyy` (two digits), weekday in front where the day matters.
- Two layers: data (mostly deterministic code) and coaching (AI-driven). Code in coaching is a
  tool or a check for the AI, never the source of coaching output. Safety is knowledge the
  AI weighs, not a hard rule that blocks; code signals and informs, it does not police.
  The training plan is the exception: code assembles it from a template with knowledge base
  values, so it works without an AI; the AI chooses between checked options and explains.
- A plan the app builds is whole or it is not stored. Complaints, illness and poor recovery
  only lead to a proposal (at most one open); a limit the athlete enters applies at once.
- Every method works by pace, heart rate or power, with effort by feel as the fallback; no
  main calculation depends on one brand's data.
- Wherever a request goes to the AI, allow free text next to a few preset choices; the answer
  can be replied to. No token or length ceilings of our own that cut a result short.
- Everything offered rests on evidence (knowledge base, with sources); the user may deviate
  unless it is dangerous or extreme, and then the app says why.
- Docs are neutral and durable: present tense, no notes about one install, no dated
  observations.
- Names are neutral in code, tests, examples and docs: `person-a`, `agent-a`, `server-a`, "the
  maintainer". CI checks the added lines (`tools/check_names.py`) and warns when the source
  changes without the docs; when there is nothing to update, use the label `no-docs`.

## Pitfalls

- Put new Dutch texts in a file of your own, `portal/static/i18n/nl/<number>-<word>.json`
  ([how](src/vibesynergy/portal/static/i18n/nl/README.md)), not in `nl.json`, where open pull
  requests conflict.
- Never put `--basetemp` or other temp files inside the worktree; a pushed temp file cannot
  be fully taken back from a public repository.
- Two open pull requests with a migration collide on the revision number: check open pull
  requests first, and renumber the later one after the earlier merges.
- After a fix lands on `main`, merge `origin/main` into every open branch; re-running a failed
  check alone reuses the old merge ref.
- Stop a long task at about 100 turns and leave a 3 to 10 line handover (done, left, where).
  Wait for CI with one command that returns only the last lines.

## Where things live

- `src/vibesynergy/`: the app (`query/`, `mcp/`, `store/`, `cli/`, `portal/`).
- `tests/`: pytest, Node and browser tests. `tools/`: repo checks.
- `brand/`: the approved artwork. Use it, never draw a new logo ([brand/README.md](brand/README.md)).
- `docs/`: FEATURES.md (what it does), MCP.md (tools), COACH_PROTOCOL.md, SOURCES.md,
  REPORTING.md, `design/`, `plan-methods/`. `deploy/` and INSTALL.md: running it.
- [SECURITY.md](SECURITY.md): reporting a security problem privately.
