# The chat's tool set: a core, and the rest looked up

Decision taken by the AI developer (#913). Code: `coach_runner/chat_tools.py`, the turn in
`coach_runner/chat.py`; tests: `tests/test_chat_tools.py`.

## The problem

A model call starts with the definitions of every tool the model may use. The chat may use over
a hundred. That fixed part is most of a short message, and it is written to the prompt cache
again, at up to twice the input price, whenever the cache has expired.

## The choice

- **A fixed core** (`CORE`): what most messages need, and every tool the chat's prompt and rules
  name. The active function adds its own tools and those its prompt names.
- **A lookup.** `chat_tool_find` lists every other tool with one line and gives the full
  description and parameters of the ones asked for. `chat_tool_call` runs one, in the same turn.
- **Slimmed schemas** (`tools.slim_schema`) for every task of the built-in AI coach.

The chat can do what it could: what may run is still `chat.function_tools`. A looked-up call is
unwrapped before the guards, scopes, undo and log see it, so it is the same as a direct call. A
call that is refused without a lookup gets the parameters with the refusal. An AI app over MCP
keeps the full tool list.

## Why not otherwise

- **Add a found tool to the tool list.** Tools are the first part of a request, so each lookup
  would write the tools, the prompt and the conversation to the cache again.
- **A set per subject, chosen from the question.** Code would guess the subject, a wrong guess
  makes the chat less able, and each subject has its own cache.
- **A provider's own tool search.** Not every provider has one.
- **Shorter descriptions only.** They carry the rules for using a tool well; without the
  repeated parts of the schemas a fifth goes, not more.

## What the chat can reach

The chat can do what an AI app can over MCP (#995). Every MCP tool is in `chat.READ_TOOLS` or
`chat.WRITE_TOOLS`, comes with a chat function, or stands in `chat.NOT_IN_CHAT` with its reason;
`tests/test_chat_tools.py` fails when a new MCP tool has no place. Two kinds of reasons:

- **The chat does it another way.** Answering and summarising (it is the coach's own voice), an
  insight written again (`chat_insight_correct`), a knowledge-base change
  (`kb_propose_change`), what an activity was (`activity_set_purpose`), applying a concept (the
  button under the answer), fine-tuning a revision (inside the replan run).
- **A limit that stays.** Free database queries, starting another paid run and bug reports:
  each is a step of the athlete's own or has its own permission.

**What the app can do** the chat can do too (`coach_runner/chat_app.py`): one tool,
`chat_app_do`, runs one of `ACTIONS`, each a route of the portal called in the same process. So
the checks, the log and the undo are the page's own, and a new button costs one line instead of
a tool. Without an action it lists them, with an action alone it gives the parameters, so the
fixed tool set stays small. The routes run on the AI's view of the data. Every write route of
the portal is an action or stands in `NOT_HERE` with its reason; `tests/test_chat_app.py` fails
until a new one is. An action with `asks` leaves VibeSynergy, cannot be brought back, lets
others see something or changes what the AI coach goes by: it runs only when the athlete's
message is a typed yes and nothing else, to the question the app put under the answer before, for exactly
the same call. The code checks that in what is stored, as for publishing. Under the question the
page shows the action with every value (`ask_card.js`), so the yes is to what is carried out and
not to how the model put it.

**Publishing** a done activity is public, so the model's word that the athlete agreed is not
enough. The code checks what is stored (`coach_runner/chat_publish.py`): the answer before read
the preview and the app put its own question under it, naming every place the text goes to; his
message is a yes and nothing else, sent from a page that showed that answer; and the call is for
exactly that preview, to the same places and with the same own texts of the text sync. A text that changed since is refused.
Under the question the page shows the exact text (`publish_card.js`), read from the server and
not retold by the model, so what he says yes to is what he saw.

**Lab results, photos and videos** are read when a question asks for them (maintainer decision).
A photo is shown to the model as a picture, a video as one frame, without the camera's data.
What came from Strava is left out, as for every AI. While a chat function writes public text, the
lab results are not available and nothing is published. Only the athlete
reads a chat answer that used them, on the page: a later turn, the rolling summary, the run log
and `vibesynergy_chat_history` leave its text out, and the coach looks a value up again. The
chat's preloaded context only says that a result is outside its range, without name or value. In
a turn that read them, a write that names a lab test is refused, as other apps read memory,
diary and plan without `lab.read`.

Deleting a diary note cannot be undone, so the chat points to the note instead. Everything else
it writes is a line in the answer, with its undo or the page where it is seen.

## Sizes

An ordinary message, without an active function, on an empty database: the tools, with the
chat's own.

| | Tools in full | Characters |
|---|---|---|
| Every tool in full | 129 | 130,000 |
| Core and lookup | 32 | 48,000 |

`tests/test_chat_tools.py` fails when the set of an ordinary message grows past 50,000
characters. A new chat tool therefore goes to the lookup by itself; it enters the core only when
most messages need it.

## Why the cache is written so often

A write to the cache costs 25 (five minutes) or 40 times (one hour) a read on a heavy model, so
the writes are most of the bill, even when most input is read from the cache. A changed tool
list makes one extra write per release. The usual cause is time: messages and runs are mostly
hours apart, longer than any cache lasts, so each starts with a full write whatever the list
is. Holding the list still is therefore needed, but not enough; what helps is a smaller start
and the right lifetime. The list has a fixed order (by name) and does not change with a lookup.

## Three smaller savings

- **The cache's lifetime** (every task). A one-hour cache write costs 2x the input price, a
  five-minute one 1.25x. `auto` measures how soon runs follow each other on the model in use;
  after a change of model it started at one hour again. It then uses the gaps on the models
  before, as the rhythm is the athlete's. The chat's rolling summary does not count as a message.
- **Repeated data once** (every task). Freshness, time zone and portal address stand in every
  tool answer; in one run or chat turn they are given the first time and again when they change.
- **No handbook in an ordinary answer** (the chat). The MCP guide sends an AI app to the coach
  handbook first. The chat has its working method in its own prompt, so its guide leaves that
  out.

## Cost with a cold and a warm cache

The fixed part (tools, guide and prompt) for one message of three model calls, on a heavy model:
4 dollars per million input tokens, 5 for a five-minute and 8 for a one-hour cache write, 0.20
for a cache read. At 2.55 characters a token the fixed part is 57,000 tokens with every tool in
full and 24,500 with the core.

| | Cold, one-hour write | Cold, five-minute write | Warm |
|---|---|---|---|
| Every tool in full | $0.48 | $0.31 | $0.034 |
| Core, no lookup | $0.21 | $0.13 | $0.015 |
| Core, with one lookup | $0.21 | $0.14 | $0.022 |

A message with a lookup is slower by one model call. The conversation, the data the tools return
and the answer come on top and are the same in every row. These are calculations from the sizes
and list prices, not a bill.
