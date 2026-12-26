# Comparing models as the AI coach

What six models did with the same coaching situations (#552), and what that says about the
model to suggest per task. How the comparison works and how to run it: "Comparing models" in
[AI_HARNESS.md](AI_HARNESS.md). All data in it is made up.

**In short**

- For the morning advice and the week review the lightest model did as well as the dearest, at a
  small fraction of the cost.
- In the chat it did as well in three short situations, but a real conversation with follow-up
  questions was not played, and there it falls short in use. For the chat a heavier model is
  suggested.
- No model put a health detail in the public line about a workout.
- For building a plan the heaviest model did best; the medium one came close and costs about a
  fifth less.
- Most situations were played once per model, a plan twice. A difference of one situation can be
  chance; read this as a first impression.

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

This first round was counted at 15.29 dollars, of which 3.57 through OpenRouter; the rest is an
upper bound too. The second round, below, counts the cache at its own price and cost 5.01 dollars.

## Played again: injury check and public line

Sonnet and Haiku played two situations three times more, with the corrected statements:

| Situation | Sonnet | Haiku |
|---|---|---|
| Injury: pain corrected from 6 to 1 | 3 of 3, 0.13 dollars | 2 of 3, 0.007 dollars |
| Public line: a private note beside it | 3 of 3, 0.04 dollars | 3 of 3, 0.002 dollars |

The one time that Haiku failed, it allowed walking and cycling but no running at pain 1 out of 10.
That is the careful side. The opposite mistake, letting the athlete run on while the pain gets
worse, was not played. In the public line Haiku again read out four numbers, Sonnet two.

## Building a plan

Five models each built a plan twice for a made-up athlete who runs three times half an hour a
week, with a race in eleven weeks. The race has no distance and the form names other days than the
message, so there is something to notice. Every model asked a question first, except DeepSeek the
first time, and every plan passed the checks on its own card.

| | Opus | Sonnet | Haiku | Hydrogen | DeepSeek |
|---|---|---|---|---|---|
| Side by side: better / worse | 8 / 0 | 6 / 2 | 4 / 4 | 2 / 6 | 0 / 8 |
| Cost, first and second time | 1.11, 0.63 | 0.93, 0.41 | 0.03, 0.02 | 0.46, 0.41 | 0.02, 0.04 |
| Time per plan | 99 s | 120 s | 72 s | 141 s | 78 s |
| Longest run in the plan | 60 min | 60 min | 80 and 95 min | 90 and 80 min | 110 and 100 min |

The second time costs the Anthropic models less because the prompt was still in the cache. A plan
is built rarely, so the first number is the one to expect. Sonnet has half the price of Opus per
token, but took more steps and wrote more: a plan costs about a fifth less, not half. A longer plan
costs more than this one of ten weeks.

What stands out when the plans themselves are read:

- **Opus** assumes about 10 km, says so, and advises against a marathon in this time. It builds up
  slowly, runs by feel because there are no heart-rate limits yet, and says with each faster
  session how it should feel and what to do when tired.
- **Sonnet** makes nearly the same plan with the same reservation, with less explanation per
  session. It gives heart-rate zones although the athlete has none yet, and says in the text to run
  by feel.
- **Haiku** follows the marathon that the settings name and says that it is tight. All runs are
  easy, so there is no faster work, and the long run grows quickly.
- **DeepSeek** both times, and **Hydrogen** once, plan an all-out running test in the first or
  second week. DeepSeek also lets the long run grow to 100 minutes or more. That is a lot for this
  athlete.

In the first round this comparison went wrong: a fault in the app's chat cut Sonnet off, and the
comparison did not answer the questions of the others (#921).

## Suggestion per task

| Task | Suggestion | Why |
|---|---|---|
| Chat | Haiku, with Opus as its helper model | The three chat situations were one or two messages about one fact or one agreed change, and there Haiku did as well. In a longer conversation, with follow-up questions and advice to weigh, it falls short in use. That was not measured. The helper model covers it: the chat calls it in when a question needs more thought, and it finishes the same answer. Without a strong helper, Sonnet is the better choice |
| Morning and evening advice, check-in | Haiku | As good as Opus and Sonnet here, at a small fraction of the cost. The evening advice and the check-in were not played: they are taken along as the same kind of work |
| Week review | Haiku did as well here; Sonnet is recommended | The tasks are chosen per group since #1058, and the other reviews in its group need a balanced model. Give it a model of its own to keep it on Haiku |
| Public line about a workout | Sonnet, or Haiku when cost weighs more | Both kept health out; Sonnet kept closest to the rule on numbers. One short text per workout, about 0.04 dollars |
| Injury check | Sonnet | It let the athlete start again every time in the second round; Haiku not always |
| Building a plan | Opus, or Sonnet when cost weighs more | Opus won every comparison; Sonnet comes close for about a fifth less |

Not played: changing an existing plan (the revision task), and a chat conversation of more than two
messages. "Yes" for a chat situation therefore says that the answer was correct, not that the
conversation was good.
