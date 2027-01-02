# The plan site: a plan from a visitor's answers

A public plan builder (#1190) gives anybody a training plan: no account, no archive, no AI. It
uses the season builder of the app and its plan templates ([plan templates](plan-templates.md)),
so there is one way to make a plan. `src/vibesynergy/plan_site/` is its engine. It has no page,
no command and no file format of its own yet.

| Module | Does |
|---|---|
| `answers.py` | `parse(data)` checks what a visitor filled in and gives `Answers`, or an `AnswerError` at the question |
| `make.py` | `Maker.open()` prepares the knowledge base; `goals()` says what is offered; `make(answers, today)` gives a `Plan` or a `Refused` |
| `view.py` | `of(plan, language)` gives the `PlanView` that every page and file draws from |
| `words.py` | The names of goals, ways of training and workouts, the glossary, and plainer words for the app's cues |

## What holds

- **Whole or refused.** A `Refused` has the reason, what would help and, when there is one, the
  question it is about. Every question but the sport and the goal takes "I don't know"; a goal
  with a race needs its date.
- **Nothing of a visitor is kept.** A plan is made on a copy of the knowledge base in memory.
  The builder gets a data folder that cannot exist. A log line written while a plan is made
  loses its text, and an unexpected error comes out as a `MakeError` with only the kind of error
  and the line of code.
- **Visitors do not meet.** Every plan has its own database and runs in an empty context.
- **The same answers give the same plan.** The start Monday is one of the answers; the builder
  takes the day before it for today. `Answers.data()` gives the answers for a file, `parse` reads
  them back, and the id of a workout is its day, sport and number.
- **No values of its own.** Lengths, intensities and sessions come from the knowledge base.
  `words.py` has names and explanations only.
- **Plain words.** No zones, codes or training language without an explanation, and no names of
  books, writers or brands: a way of training has an ordinary name. Tests read every text of a
  view for both.

## How a view reads

Workouts are written out from their templates once per measure with a known threshold (heart
rate, pace, power) and once by feel, so a step has all of them side by side. Without a threshold
a plan goes by feel. A result of a run, or of a cycling or swimming test, gives an estimated
threshold; the view says that it is an estimate. Length goes by time, and a swim by metres. The
kilometres of a run are an estimate, shown with "±", and absent when the threshold pace is not
known.
