# Chat function "texts" (#665)

Status: proposal, not approved. A small addition inside the approved chat pattern (#382).

## Purpose

Shape the name and public text of an activity with the AI coach, before or after publishing.

## Shows by default

"Texts" in the chat's functions. A small form: which activity (default: the latest one not
yet published), tone (short, factual, upbeat) and free text ("mention the headwind"). The
answer is the proposed name and public text with the publication preview under it. The
athlete can reply in free text and the coach revises.

## Behind a tap

Earlier versions with restore, and the full preview of what Strava and Garmin receive.

## Where it lives

The chat, and a button on the activity page's text section that opens the chat with the
activity filled in.

## How a proposal applies

- Not yet published: the text is saved at once (a new version, with undo). Nothing is sent.
- Already published with text sync on: a saved text goes out to Strava and Garmin, so it is
  shown first and saved by "Use this text".
- Publishing itself stays the athlete's own action. With automatic publishing on, the
  answer says the text goes out with the next publication.

## Data shape

No migration. `coach_runner/functions.py` gets a `Function` with a new preview type
`activity_texts`; `docs/coach-prompts/texts-chat.md` holds the instructions. Tools added
while active: `vibesynergy_activity_texts`, `vibesynergy_activity_set_texts`,
`vibesynergy_activity_restore_text`, `vibesynergy_activity_publication_preview`. The public
text follows the handbook's privacy rules; the private text is context only and is never
quoted. It works with "Your own AI agent" like the other functions (#655).

## Build steps

1. Function, form and tool list, with a test that pins the list.
2. Prompt article and its index entry.
3. Preview card in the chat and the activity-page button; phone width; i18n.
4. FEATURES.md, COACH_PROTOCOL.md, changelog.

## Open questions

| Question | Recommended default |
|---|---|
| May the function publish? | No; it writes and previews |
| Tone choices from the KB or fixed? | From the KB method, one place to change |
| Also the private text? | No; this function is about what others see |
