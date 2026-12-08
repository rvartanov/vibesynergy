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
  checks you ran. Never merge or deploy as an agent; a person does that.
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
- Every pull request that changes `src/`, `Dockerfile` or `deploy/` adds a line under
  `## Unreleased` in `CHANGELOG.md`, or carries the `no-changelog` label. Never write a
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

## Where things live

- `src/vibesynergy/`: the app (`query/`, `mcp/`, `store/`, `cli/`, `portal/`).
- `tests/`: pytest, Node and browser tests. `tools/`: repo checks.
- `docs/`: FEATURES.md (what it does), MCP.md (tools), COACH_PROTOCOL.md, SOURCES.md,
  REPORTING.md, `design/`, `plan-methods/`. `deploy/` and INSTALL.md: running it.
- [SECURITY.md](SECURITY.md): reporting a security problem privately.
