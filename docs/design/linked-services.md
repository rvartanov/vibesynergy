# Linked services for an AI agent (#625)

Status: proposal, not approved. Nothing is built.

## Purpose

An AI agent that works with VibeSynergy can find out which services are linked, what it can
do with each, and where to do it. It never sees a credential and never gets a made-up answer
about something a service cannot do.

The request was a pass-through proxy to Strava, Garmin and intervals.icu with its own rights.
**The advice is not to build one.** Each of the three services already has its own MCP server,
and two of them do not allow a pass-through proxy.

## Per service

| Service | A proxy in VibeSynergy? | The door for an agent |
|---|---|---|
| Strava | No. Strava's [API policy](https://www.strava.com/legal/api_policy) forbids a pass-through proxy and any MCP server that exposes its API or data (section 5.16) | Strava's own MCP connector, for personal use of one's own data (section 3.5). It needs a Strava subscription and only reads |
| Garmin | No. It would be a second copy of the same tools | [Slurp](https://github.com/rvartanov/slurp-garmin-mcp), a separate Garmin MCP server: the full Garmin toolset, OAuth sign-in, read or write per connection, ended at once by its owner |
| intervals.icu | No. Its [API terms](https://www.intervals.icu/api-terms/) do not allow an app to simply proxy, mirror or repackage the API as an equivalent service (clause 4.2) | Its own [MCP connector](https://www.intervals.icu/connector/), which reads and writes. For the copy of VibeSynergy's plan there are the `vibesynergy_icu_*` tools, with scope, role, approval, version check, audit and undo |

What VibeSynergy itself does with these services (sync, publishing, sending workouts) does
not change.

## What a central role service adds

[MegaVibe Dashboard](https://github.com/rvartanov/megavibe-dashboard) (MVD) has roles,
grants, approvals, audit and a vault for a whole installation. It has no tools for these
three services, and its own design leaves connections to further providers open. So it does
not replace this work, but it decides what must not be built here:

- no second model of roles and grants, and no second store of credentials for other
  programs. VibeSynergy keeps its scopes, its three roles and `WRITE_POLICY`;
- when MVD is used, it can say **who** an agent is: VibeSynergy would accept its short-lived
  agent token and map the role in it to a connection here. That is a sign-in change with its
  own issue and security review. Nothing below depends on it.

## Shows by default

Nothing new in the portal. In MCP one read-only tool, `vibesynergy_linked_services`
(scope `read`).

## Behind a tap

Nothing. Rights stay where they are: Settings → Sharing → Coach apps.

## Where it lives

`mcp/tools/orientation.py`, over a small module in `query/`. The statuses come from the
source registry and the last sync; the text per service is fixed in code and reviewed like
any other text for the model.

## Data shape

No table and no migration. One row per service:

- `service`, `linked` (yes or no), `status` (`ok`, `sign_in_needed`, `paused`),
  `retry_at` when the service asked VibeSynergy to wait;
- `here`: the VibeSynergy tools for it that this connection may call, and the ones it lacks
  a scope or role for, with the name of what is missing;
- `elsewhere`: the other door, when there is one (name and public documentation link);
- `not_supported`: what cannot be done, with the reason.

Never in the answer: tokens, keys, account names or ids, addresses of this install.

## Rules for a new intervals.icu tool

The connector of intervals.icu comes first. Only an operation that VibeSynergy itself needs
for its plan becomes a named tool, in its own small pull request. Each one:

- uses the existing client, so pacing, the wait after a rate limit and the redaction of
  errors are shared with sync;
- has a scope and an entry in `WRITE_POLICY`. Calendar writes keep `plan.write`. The first
  write outside the calendar adds an opt-in scope, off for every existing connection;
- returns intervals.icu's own ids, and a cursor when there is more;
- for a write: reads the current version first, keeps a before snapshot for undo, and after
  a timeout reads back and reports `uncertain` instead of sending again;
- for a delete: needs the athlete's own agent or an approval, never a bulk call;
- leaves out activities that intervals.icu got from Strava.

There is no tool that takes a free method and path. The rights check would then have to
understand every path of somebody else's API, and one mistake turns a read right into a
write right.

## Ways considered

| Way | For | Against |
|---|---|---|
| **Overview tool** (advised) | Small, no migration, no new rights model, within each service's terms | The athlete connects each service's own MCP server to the agent once |
| Nothing | No work | An agent has to guess where to go |
| Proxy for one or all services | One door and one place for rights | Strava and intervals.icu do not allow it; Garmin would exist twice; it needs a grant table, a rights page, a call ledger and a security review |

## Build steps

1. `vibesynergy_linked_services`, with tests that a planted secret, account id and address
   never appear in the answer, and that the listed tools match the connection's scopes and
   role. `MCP.md` and `FEATURES.md` describe it.

After step 1 the issue can close.

## Open questions

| Question | Recommended default |
|---|---|
| Overview tool, or nothing? | Overview tool |
