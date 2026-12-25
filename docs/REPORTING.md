# Reporting a bug or asking for a feature

Both go through [GitHub issues](https://github.com/rvartanov/vibesynergy/issues/new/choose).
You need a (free) GitHub account. In VibeSynergy, **Report a bug** in the footer of every page
(and under Settings → System) opens a new bug report with the version, the page, the error and your browser already filled
in.

The issues are **public**. Leave out health values, names, addresses, tokens and private links.
Dutch or English, both are fine.

## Through an AI app

An AI app that you gave the permission **Draft bug reports and feature requests** looks for an
existing issue and prepares a report or comment for you ([MCP.md](MCP.md)). It gives you a
link: read the text, and submit it yourself. Nothing is filed without you.

**Letting an app file by itself** is possible, and off until you do both:

1. Store a GitHub token on the server with `vibesynergy support issue-token` (it asks for the
   token and checks that it works, not that it can do nothing else; `--remove` forgets it).
   Reports are public and stand under the name of the token's account.
   - Reports go to your own repository (a fork, `[bugs] repo`): a fine-grained token for that
     one repository with only the permission Issues (read and write).
   - Otherwise: a classic token with only the scope `public_repo`, of a separate bot account
     that has nothing else. GitHub gives fine-grained tokens no access to a public repository
     of someone else.
2. Give the app the permission **File those reports on GitHub by itself, in public**
   (`issues.file`), next to the one above.

The app is told to show you the text and ask first, but VibeSynergy cannot check that it did.
The text is screened for personal data; that check does not recognise every name or health
detail. The server files at most five reports and twenty comments in 24 hours, all apps
together. The app's activity under Settings → Sharing shows the number of what it filed.

## A bug report

Something doesn't work as it should. It's picked up when these are in it (the form asks for them):

| Needed | Why | Example |
|---|---|---|
| What happened | To know what to look for | "The calendar's week view shows an empty week" |
| What you expected | Sometimes it works as designed | "My sessions for next week" |
| Steps to make it happen again | Without them it can't be checked or fixed | "Open Plan → Calendar, Week, go to next week" |
| Version | Fixed already, or new? | `0.1.0-beta.0.44 · 1a2b3c4` (footer, or `vibesynergy version`) |
| How it's installed | Container, uv or source behave differently | "Container on Docker Desktop" |
| Computer and browser | Some bugs only show in one | "macOS 15, Safari 18" |

Helps a lot, when you have it:

- **A screenshot** (drop it in the form). Check it for personal data first.
- **The log**, the last 50 lines: `docker compose logs --tail 50 vibesynergy` (container) or
  `journalctl --user -u vibesynergy -n 50` (Linux service).
  For a slow page, look for `slow request`: it gives the page's route, how long it took and
  which functions ran meanwhile (names and times only).
- **Once or always?** And did it work before an update?

## A feature request

Something you miss, or an idea. It's weighed when these are in it:

| Needed | Why | Example |
|---|---|---|
| What you want to do, and what stops you now | The problem first: there may be a better answer than the first idea | "After a long ride I want to see my fuelling, but I have to check two apps" |
| Why it matters, and how often | To weigh it against other work | "Every long weekend ride" |
| Where in VibeSynergy | So it reaches the right part | "Coach and training plan" |

Optional: how you picture it (a sketch, an example from another app), and what you do now instead.

## What happens next

1. A new issue is read and labelled within a few days: `bug` or `enhancement`, and a priority
   `P1` (blocks use), `P2` (soon) or `P3` (later).
2. **Something needed is missing**: it gets the label `needs-info` with a question. Without an
   answer within 14 days it is closed. You can reopen it by answering.
3. **Picked up**: the issue links to the change that fixes it, and is closed when the change is
   merged. The next update brings it (`vibesynergy update`, **Update now** in Settings → System,
   or a new container image).
4. **Not doing it**: closed with the reason (for example out of scope, or it can't be done
   with a source's API).

VibeSynergy is beta and has one maintainer: a complete report is the fastest way to a fix.

## Security problems

Don't open a public issue for a security problem (for example a way past the login). Use
GitHub's private report instead: **Security → Report a vulnerability** on the repository.
