# Coach screen (#1045)

Status: approved by the maintainer on a clickable example; built.

## Purpose

One simple screen: how you are, what to do, and the chat with your AI coach for the rest. For
someone who wants the easy version of the app, and for someone who does everything from here.
It changes what you see, never what the AI coach may change (#844).

## Shows by default

- **On top, small:** the start page's status (today's advice in one sentence, with its colour),
  three facts (recovery, fitness, sleep),
  today's session and the next one. All from the app's own calculations: it works without an
  AI coach and without data that only one brand has. What is missing shows as a dash.
- **The rest is the chat:** the same main conversation as in the chat window. A chart or card
  appears between the messages only when it helps, small first.
- **Above the message field:** the buttons that fit the moment, as many as fit on one line and
  four at most. The morning check-in while it is open, how it went after a workout, today's
  session before it, tomorrow in the evening, looking back at the end of the week, a race within
  two weeks, an open complaint. A button you used makes room for the next.
- Alerts that need you stay on top, as on every page.

## Behind a tap

- A fact or a session asks about it in the chat. What the app can show by itself (recovery, fitness,
  sleep, the week) is there at once, without a model; "What does this say?" under it asks the AI
  coach. Without an AI coach a fact opens its page.
- While you type on a phone, the message field stays above the keyboard; the suggestions and
  the tabs step aside until you are done.
- On a phone the top folds to one line while you talk; the arrow brings it back. From 900
  pixels the overview stands at the left and the chat takes the rest. There the
  overview has room for the app's own week (open), the activities of the last 7 days and the
  month, one at a time, drawn by the pages' own components (`chat_parts.js`). On a phone they
  are behind one closed row.

## Where it lives

`#/focus`, with a button in the header of every page. The button on the screen itself goes back
to the full app. The device remembers which of the two opens first; a link to a page always
opens that page. A shared view does not have it: the chat is the owner's.

## First setup

While a first step is open (a source, zones, an AI coach, a goal), the start page's **Get
started** card stands under the overview: open when there is nothing to show yet, one row without an AI coach, and else the button **First
steps** above the message field, so the chat keeps its room. With an AI coach the zones and the goal are done in the conversation: the
app shows the zones page as a part, and the AI coach helps to choose a goal. A sign-in, a key or
a password is only ever typed on its own page.

## Not in this step

Live conversation (#1048). The device itself listens and reads aloud (`speech.js`), or a paid
service does, chosen per device (`speech_service.js`, `coach_runner/speech.py`).
