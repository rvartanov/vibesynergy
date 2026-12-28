# Full AI mode (#844)

Status: approved design; every step of section 11 is built. The mode is off until the athlete
switches it on. How much the AI coach may change on its own is his choice; it asks first until
he chooses more (section 4, B).

## 1. Purpose

One AI coach follows the athlete all day in one continuing conversation. It notices new data,
starts the conversation when something matters, adjusts the plan where needed, and can be
answered at any moment.

Most parts exist: the permanent main chat (#382), the trigger inbox and the handler per task
(#643), roles (#118), continuous advice (#90) and plan revisions with undo (#229). What is missing:

- the AI coach cannot open a chat message itself; it only answers one, or sends a report;
- its own plan changes outside free slots wait for approval, whatever their size;
- an agent over MCP has to poll, and nobody notices when it stops;
- the setup is spread over a handler per task, a role and several switches.

## 2. What it is

Full AI mode is **one switch over what exists**, not a second coach, scheduler or chat.

- **One AI coach holds it**: the primary one, either the AI coach in VibeSynergy or one connected
  AI app. Other AI coaches stay advisory.
- **Permanent means the conversation, not a running model.** Code watches the data. The AI coach
  is started for an event, reads the summary, its memory and what changed, acts, and stops.
  Waiting costs nothing.
- **An always-on agent is never "My own agent".** That role counts every write as approved,
  because the athlete is present in the session. An agent that wakes up by itself has no athlete
  present, so full AI mode requires the role *Primary AI coach*. The switch says so and offers to
  change the role.

| The AI coach does | Stays deterministic code |
|---|---|
| Daily advice, reviews, reactions to check-ins, pain and workouts | Sync, storage, metrics, zones, the sleep check |
| Deciding whether something is worth a message | Detecting changes, bundling them, the contact window |
| Choosing and wording plan changes | Rendering workouts, plan checks, revisions, undo |
| Weighing safety signals with the person | Computing those signals, and the fixed rules as fallback |
| Answering in the chat | Roles, the limits in sections 3 and 4, the monthly budget |

## 3. What the athlete always decides

This list holds at every level of section 4. The server enforces it; it is not only an
instruction to the model. "Decides" means that the athlete asked for it in their own words, or
approved a proposal for exactly this change.

| Always the athlete's | Why |
|---|---|
| Goals, races and events, and their A/B/C priority | They are what the plan is for |
| Available days and hours, sports, training method and other plan settings | They are the athlete's life, not coaching |
| Sessions the athlete set or edited, and weeks they agreed to | An agreement is not reopened silently |
| Thresholds and zones | Every later session follows from them |
| Ending a limit, or calling a complaint over | Only the athlete feels whether it is |
| Publishing or unpublishing, and the athlete's own texts | Others see it. The public insight line keeps its own setting |
| Anything that reaches other people, costs money outside the budget, or deletes data | It cannot be undone |
| The mode itself: rights, role, budget, contact window, model, connections | An AI coach never widens its own room |

"Agreed to" is a single choice: a session or week the athlete set, edited or approved by itself. A
whole season or revision applied in one go is the plan the AI coach works from, not an agreement
about each session in it.

Knowledge-base changes keep their rule: with grounds they apply with undo, without they wait
(#236). A diagnosis is outside the AI coach's work altogether; it refers to a professional.

Two of these are stricter than today, for changes the AI coach starts itself: today the primary AI
coach may end a limit directly, and "My own agent" may do nearly everything directly.

**Data is never a yes.** A workout title, a note from another source, an event or another agent's
message cannot approve anything. Approval is a tap in the portal, or the athlete's short yes in the
chat to a question about one open proposal. An approval covers that proposal and nothing else.

## 4. What it may change by itself

| | A. Coming days | B. Ask first (default) | C. Whole plan |
|---|---|---|---|
| Move, swap, ease, shorten or skip a session inside the plan horizon (9 days by default) | at once | waits | at once |
| Fill a free slot in a week that has its note | at once | at once, within the week's target, his hours, rest days and limits | at once |
| A harder or longer session, within the week's target | at once | waits | at once |
| Raise a weekly target | waits | waits | at once, within the athlete's hours |
| Weeks beyond the horizon: notes, targets, phases | waits | waits | at once, as one revision |
| Section 3 | athlete | athlete | athlete |

In all three, "at once" means visible: a chat message says what changed and why, with Undo and
room for a reply. A rebuild by the replan task keeps its own switch and rule (#229).

**B, asking first, is the default when the mode is switched on.** The athlete can choose A or C
in the settings.
Because season changes are harder to notice than a moved session, C adds:

- A change beyond the horizon is one revision, however many weeks it touches, with one Undo.
- Its message names the cause, the weeks that change and what it means for the goal.
- It changes the fewest weeks that solve the problem. No cause, no change.
- The plan checks run on the result first. A finding is fixed or named in the message.
- Weeks the athlete agreed to and sessions they edited stay as they are; where they are in the
  way, the AI coach asks.

Further rules for changes at once:

- A past or completed session is never changed.
- The fixed rules for illness and real pain stay a floor: the AI coach can be stricter, not milder.
- A change the athlete undid is not made again unless the athlete asks.
- Each change to a session is one plan version with the AI coach as author. Undo restores the version before
  it, and is refused with a reason when a later change touched the same session.

## 5. When it wakes and when it speaks

| Event | Wakes the AI coach |
|---|---|
| A chat message or a reply | at once |
| Pain, an injury, a note | at the next check |
| A finished workout | once its copies are merged (5 quiet minutes, 30 without the Garmin copy) |
| Sleep, HRV, check-in, plan change | after the existing quiet window (30 minutes by default) |
| Morning, evening and week moments | at their set times |

Changes that arrive during a run go to the next one; there is one run at a time. The existing
advice check still decides cheaply whether new measurements matter.

**Silence is the default.** The AI coach speaks first only when the athlete has something to do or
know: the advice or a session changed, a question whose answer changes the plan, a missed key
session, or a goal at risk. Otherwise it stores what it saw for the next regular moment.

- At most 2 messages a day that it starts itself, next to the set moments. This is a setting.
  Urgent safety messages do not count.
- The contact window holds, with its one urgent exception (#119).
- An unanswered question is not repeated. It names what happens without an answer, and that is
  always the easier option.

## 6. The two-way channel

- **Chat is the conversation.** What the AI coach starts is a message in the main chat. A report
  is linked there, not copied.
- **Push is the doorbell.** It opens the chat at that message. The push shows no health details;
  "Your AI coach changed today's session" is enough for a lock screen.
- **A reply** goes the way of every chat message: straight to the AI coach in VibeSynergy, or to
  the inbox of the connected agent. The chat shows "Seen" once the agent has picked it up.
- **Watch:** a phone may mirror the push. Replying from the watch is not part of this design.

### How a connected agent hears about it

| Option | Result |
|---|---|
| Poll every few minutes (today) | Works everywhere, slow in a conversation |
| **Long poll: `vibesynergy_events` with `wait_s`** (chosen) | The call stays open until an event arrives or the time is up. Seconds of delay, and no address to expose |
| Webhook to the agent | Needs a public address and a secret per agent. Outgoing links were removed on purpose ([EVENTS.md](../EVENTS.md)) |

`wait_s` is limited (50 seconds proposed) because proxies and AI apps cut long calls; the agent
calls again. An app that cannot run by itself cannot hold the mode live. It can still handle
tasks when it is opened, as today.

## 7. Cost

- AI coach in VibeSynergy: the monthly cap stays the limit. [COACH_RUNNER.md](../COACH_RUNNER.md#costs)
  puts a daily run at roughly $0.40 to $1.00. Two set moments, two updates and one conversation of
  that size a day come to about $60 to $150 a month. That is arithmetic, not a measurement, and
  can exceed the default cap of $95. The switch shows an estimate from the install's own runs.
- Connected agent: no API cost in VibeSynergy; it uses the athlete's own subscription.
- The mode never raises the cap and never moves from the agent to paid API runs by itself.

## 8. When it fails or is switched off

- **Heartbeat.** The page shows when the AI coach was last active. A connected agent counts as
  away after 3 hours without a call, the grace a missed run has today. The athlete gets one
  message, the fixed rules give the advice, and a waiting chat message says that nobody has read
  it yet.
- **Budget reached:** the same, with the budget as the reason.
- **Switched off:** effective at once. A run in progress stops at its next safe point and further
  changes are refused. Handlers and switches per task were never overwritten, so they simply
  apply again. Applied changes stay, with undo; open proposals keep waiting.
- **Without an AI coach** the switch is greyed with the reason, and everything works as today.

## 9. What the athlete sees

Settings → AI coach, at the top: **Full AI mode**, off by default.

- By default: the switch, one sentence on what it does, who the AI coach is, and "Last active".
- Behind a tap: what it may change (section 4), what always stays with the athlete (section 3),
  messages per day, and the cost estimate.
- In the chat: a quiet icon with an accessible name while the mode is on. A change shows as one
  line with Undo.
- On the Coach page, a list of what the AI coach changed: what, why and when, for the last weeks.

No new home or tab. Text in Dutch and English, checked at 375 and 320 pixels.

## 10. Data and enforcement

- **Settings:** `full_ai = {on, holder, level, messages_per_day}` in the runner settings document;
  no migration. `level` is `ask`, `days` or `plan` (B, A, C), `ask` by default. Only the portal can write it; no MCP
  tool can. Every change is audited.
- **Rights:** one new check in `query/plan_proposals.gate`, next to the standing approval for free
  slots. It passes only when the mode is on, the caller is the holder with the primary role, and
  the change fits the level and section 3. Everything else stays a proposal.
- **Undo:** `plan_chat_change` already stores a change with its inverse. Reusing it for changes
  without the athlete's words needs a `kind` column, so one small migration.
- **Messages the AI coach starts:** a new write tool for the main chat, for the holder only, with
  an idempotency key, the daily maximum and the contact window checked on the server.

## 11. Build steps

Each step is one small pull request and changes nothing while the mode is off.

1. Settings, holder and role check, heartbeat, and the fallback when the AI coach is away.
2. Messages the AI coach starts, with push, the daily maximum and the contact window.
3. `wait_s` on the event tool, and "Seen" in the chat.
4. The rights check with the three levels and undo: first the sessions inside the horizon, then
   the weeks beyond it. This crosses a trust boundary, so it gets an
   independent review.
5. The settings page with the cost estimate and the list of changes, then the protocol, harness and feature docs.

Steps 1 to 3 already give a live coach that asks first (level B). Step 4 adds A, then C.

**Tests that decide whether it is safe:** every row of section 3 refused at every level; text in a
title, note or event never counts as approval; an advisory app and "My own agent" cannot hold the
mode; an undone change is not repeated; a silent agent leads to one message and no API cost;
switching off during a run stops further changes; two events at once give one run.

## 12. Not in this design

More than one athlete (#529), replying from a watch, voice, and a choice of model (#552).
