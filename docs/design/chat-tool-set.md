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

## Sizes

An ordinary message, without an active function, on an empty database. Tokens are estimated at
4 characters each.

| | Tools in full | Characters | Tokens |
|---|---|---|---|
| Every tool in full | 104 | 124,000 | 31,000 |
| Slimmed schemas | 104 | 99,000 | 25,000 |
| Core and lookup, with the chat's own tools | 31 | 44,000 | 11,000 |

`tests/test_chat_tools.py` fails when the set of an ordinary message grows past 50,000
characters. A new chat tool therefore goes to the lookup by itself; it enters the core only when
most messages need it.

## Cost with a cold and a warm cache

The fixed part (tools, guide and prompt) for one message of three model calls, at an input price
of 2, a one-hour cache write of 4, a cache read of 0.10 and output of 10 dollars per million
tokens. A lookup adds one model call, about 200 tokens written and 400 read.

| | Cold cache | Warm cache |
|---|---|---|
| Every tool in full | $0.149 | $0.011 |
| Core, no lookup | $0.062 | $0.004 |
| Core, with one lookup | $0.067 | $0.009 |

A message with a lookup is slower by one model call. These are calculations from the sizes and
list prices, not a bill.
