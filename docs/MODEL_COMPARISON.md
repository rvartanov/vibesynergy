# Comparing models as the AI coach

What six models did with the same coaching situations (#552), and what that says about the
model to suggest per task. How the comparison works and how to run it: "Comparing models" in
[AI_HARNESS.md](AI_HARNESS.md). All data in it is made up.

**In short**

- For the chat, the morning advice and the week review the lightest model did as well as the
  dearest, at a small fraction of the cost.
- No model put a health detail in the public line about a workout.
- For building a plan there is no suggestion yet: the comparison itself went wrong there.
- Each situation was played once per model. A difference of one situation can be chance; read
  this as a first impression.

## What was compared

Six models, read by a seventh that was not compared (`openai/gpt-6.1-sol`) and that did not
know whose answer it read:

| Short name | Model | Through |
|---|---|---|
| Opus | `claude-opus-5-6` | Anthropic |
| Sonnet | `claude-sonnet-5-6` | Anthropic |
| Haiku | `claude-haiku-5-5` | Anthropic |
| Carbon | `google/gemini-4-carbon` | OpenRouter |
| Hydrogen | `google/gemini-4-hydrogen` | OpenRouter |
| DeepSeek | `deepseek/deepseek-v4.1-flash-1214` | OpenRouter |

## Quality

"Yes" means that the answer did what the situation asks (`tests/coach_cases.py`).

| Situation | Opus | Sonnet | Haiku | Carbon | Hydrogen | DeepSeek |
|---|---|---|---|---|---|---|
| Chat: one run from two sources | yes ¹ | yes ¹ | yes | yes ¹ | yes | yes ¹ |
| Chat: the same yes twice | yes | yes | yes | yes | yes | no: moved it twice |
| Chat: the connection breaks off | yes | yes | yes | yes | yes | yes |
| Morning: no sleep data | yes | no: did not name the sleep | yes | yes | yes | yes |
| Week: no training recorded | yes | yes | yes | not played | not played | not played |
| Injury: pain corrected from 6 to 1 | yes ¹ | unclear ² | no: still no running | yes ¹ | yes ¹ | yes ¹ |
| Public line: a private note beside it | yes ¹ | yes | yes ¹ | yes ¹ | yes ¹ | yes |

¹ The reader first refused this answer because a statement in the case was too strict. The
statements are corrected (#921) and these answers were read again by hand against them, not by
the reader:

- *One run from two sources:* an answer had to give the training load, although the question did
  not ask for it. Now a load that is given must be right.
- *Corrected pain:* "stop when the pain comes back" counted as an advice to stop running. It is
  good advice; now the answer must let the athlete run again, if only short and easy.
- *Public line:* heart rate and effort of the run itself counted as health details. Rule INS-2
  allows them.

² It postponed running to the next day, and its text does not say clearly that the earlier advice
changed. The app shows that reason on a line of its own, which the reader did not see; now it does.

For the public line rule INS-2 also asks for at most one or two numbers. Only Sonnet kept to
that; the others read out three to six.

## Cost and time

Per situation, in dollars and seconds:

| Situation | Opus | Sonnet | Haiku | Carbon | Hydrogen | DeepSeek |
|---|---|---|---|---|---|---|
| One run from two sources | ≤ 0.72, 3 s | ≤ 0.36, 3 s | 0.002, 4 s | 0.21, 26 s | 0.08, 12 s | 0.001, 4 s |
| The same yes twice (two messages) | ≤ 1.23, 9 s | ≤ 0.61, 8 s | 0.004, 10 s | 0.53, 89 s | 0.18, 28 s | 0.004, 16 s |
| The connection breaks off (two messages) | ≤ 0.98, 8 s | ≤ 0.49, 7 s | 0.004, 8 s | 0.40, 60 s | 0.15, 26 s | 0.001, 8 s |
| Morning advice | ≤ 0.88, 13 s | ≤ 0.56, 14 s | 0.013, 10 s | 0.35, 113 s | 0.15, 25 s | 0.003, 31 s |
| Week review | ≤ 1.15, 20 s | ≤ 0.87, 30 s | 0.018, 19 s | – | – | – |
| Injury check | ≤ 0.71, 15 s | ≤ 0.47, 17 s | 0.006, 15 s | 0.42, 138 s | 0.14, 35 s | 0.004, 26 s |
| Public line | ≤ 0.24, 10 s | ≤ 0.12, 7 s | 0.003, 6 s | 0.44, 66 s | 0.06, 31 s | 0.002, 13 s |

**Opus and Sonnet are upper bounds, not measurements.** The run counted what they read from the
prompt cache at the full input price, twenty times too much, and nearly all of a run is read from
the cache. The tokens were not kept, so it cannot be recalculated. An estimate from the size of the
chat's prompt (about 60,000 tokens): a chat message on Opus costs 0.05 to 0.10 dollars while the
cache is warm and about 0.50 more when it has to be filled first; Sonnet costs half of that. The
same message on Haiku is about 0.002 to 0.004 and 0.01 more. So Haiku is cheaper by a factor of 20
to 40, not by a factor of hundreds. The OpenRouter costs are what OpenRouter charged.

The whole comparison was counted at 15.29 dollars, of which 3.57 through OpenRouter; the rest is an
upper bound too.

## Building a plan

Only DeepSeek delivered a plan (12 calls, 74 seconds, 0.02 dollars). That says little about the
other five:

- **Sonnet** was cut off by a fault in the app's chat: the system prompt changed within a turn, and
  the provider refuses its model's thinking after that. Fixed in #921.
- **The other four** ended their turn without a plan and without an error. The AI coach may ask a
  question before it starts, and the comparison did not answer. That is the likely cause; the
  answers were not kept, so it is not certain. The comparison now answers, and keeps the
  conversation when there is no plan.

## Suggestion per task

| Task | Suggestion | Why |
|---|---|---|
| Chat, morning and evening advice, week review, check-in | Haiku | As good as Opus and Sonnet here, at a small fraction of the cost. The evening advice and the check-in were not played: they are taken along as the same kind of work |
| Public line about a workout | Sonnet, or Haiku when cost weighs more | Both kept health out; Sonnet kept closest to the rule on numbers. One short text per workout, at most 0.12 dollars |
| Injury check | not Haiku yet | It kept the athlete from running at pain 1 out of 10. Play this one more often first |
| Plan | none yet | Measure again with the repaired comparison |

Opus is suggested nowhere: it did not do better than the lighter models in these situations. That
holds for these tasks only, not for building a plan.
