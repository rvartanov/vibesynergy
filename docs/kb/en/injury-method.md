# Injury method: which sports load a body part

## What this is
VibeSynergy's safety rules (#328) assess every open complaint separately and per sport. High pain (7/10 or higher) that lasts briefly (seconds or minutes), comes and goes and only occurs with certain movements, while the pain at rest is known and lower and there is no pain at night, rests only the sports that load that body part. The rest of the day stays without hard training, and the advice recommends having the complaint assessed by a physiotherapist or doctor. All other high pain (continuous, frequent, hours, at rest, during or after effort, at night, getting worse, radiating or electric, or an unknown pattern) gives rest for the whole day, as always.

The code passes the outcome on as a signal (``pain_7``, ``pain_scoped``) with the reason; the AI coach may deviate from it with a written-out weighing. This article gives the values the code reads for that. Without this article, without `[scoped] max_pain` or without a table for the body part, it stays rest for the whole day, and the advice names the missing rule. This is not a diagnosis.

## What a pain score means: 3 and 4 are two limits
The same latest pain score has a different, intended threshold in two places. The values are in one place in the code (`injury_assessment`) and this text, the help texts and the tests read them there.

| Pain | Warning on the complaint (diary) | Advice of the day |
|---|---|---|
| unknown | none (unknown is never "no pain") | nothing from the score |
| 0–2 | none | no restriction from the score |
| 3 | none | something to weigh before hard work; the athlete decides |
| 4–6 | yes, "above 3" | something to weigh before hard work; the athlete decides |
| 7–10 | yes | rest, or only the loaded sports rest with a short, changing, movement-linked pattern |

The warning in the diary reports a complaint that stands out (above 3, three days worse, no score any more). The day assessment is deliberately more sensitive, because it decides what is sensible today. The advice explains this: at 3/10 it says the pain already counts for today, one step earlier than the warning. The day's maximum score and the movement pattern apply as above. Any change to these limits is a deliberate choice of the maintainer.

## How the AI coach weighs this
Everything below is knowledge the AI coach weighs together with the athlete and the context. These are not rules that block: the code gives signals (the pain pattern, the kind of night pain, an assessment by a professional, how the complaint reacts to load) and the coach weighs them, explains why, and proposes what is possible: training around it, sparing the area, adjusting a session. A complaint is a diary entry: the plan changes only when the athlete says yes. The sessions do follow a limit he sets himself at once. Only danger stays hard and always gets its reason: illness, a red-flag note, a complaint that changes how you move and a complaint that gets worse. What is not filled in is unknown and never "no complaints".

### Night pain: position-dependent or not
- Pain at night that only occurs when you lie on the area and eases when you change position is usually mechanical (for example in a shoulder). That is a reason to limit the load on that area, not a reason for rest for the whole day.
- Pain that wakes you at night whatever the position, or that is constant, is a warning sign. A reason to have the complaint assessed quickly, and until then to be careful: no hard training, and the coach asks further (fever, unexplained weight loss, loss of feeling or strength make it a red flag).
- If you do not know which of the two it is, ask positively ("does it get better when you turn on your side?") and treat it as the second until the answer is there.

### When to have it assessed by a professional
Recommend a physiotherapist or doctor for: pain of 7/10 or higher that returns, night pain that does not depend on position, radiating pain, tingling or loss of strength, a complaint that is not better after two weeks or gets worse sooner, and a complaint after a fall or a blow. That is care advice and is separate from the training restriction: even without a restriction the coach can recommend an assessment. The coach never makes a diagnosis.

If a professional has assessed the complaint, that professional's advice weighs heavily: "keep training, avoid these movements" makes a restriction per movement or sport possible, also with radiating pain or night pain that the professional has assessed. A red flag always weighs more than that advice.

### Sessions that spare the area
A session that demonstrably spares the area may stay while the sport itself is restricted: swimming with only a leg kick for an upper-body complaint, cycling or running for an arm complaint, trunk stability without support on the hands, mobility of the other body part. The coach says in the note on the session why it spares the area. When in doubt, they choose the gentler variant and ask how the complaint was during and the day after the session.

### Looking back: a period without exact days
If the athlete tells about a complaint from previous weeks, record a range of scores over a period and an approximate start ("since about three weeks, mostly 3 to 5, sometimes 7") and do not invent exact dates or daily scores. A range is less certain than a measurement and weighs that way: it gives the course (better, stable, worse) and the duration, but does not prove daily pain. Gentler sessions that the coach skipped because of an old complaint are looked at again as soon as the complaint eases.

## Shape
- `[scoped]`: `max_pain`, the highest pain score (0-10) at which the restriction per sport may apply. Above it, it is rest for the whole day.
- `[regions.<body part>]`: `sports`, the sport families that load the part (`run`, `ride`, `swim`, `walk`, `strength`, `core`, `mobility`), and `exercises`, exercises to leave out (free text, shown as is). A body part without a table (here deliberately: head, chest, abdomen, other) stays rest for the whole day.
- `[resume]`: `nl` and `en`, what must be true before the restricted sports come back.

A session whose sport does not fit a family (for example "Workout") counts as restricted: it could load the area.

## Basis
VibeSynergy's interpretation, with a wide margin: a body part is listed under every sport that loads it noticeably, even lightly (cycling for calf and foot, swimming for hip and knee through the kick). The pain-monitoring model for tendon complaints (Silbernagel et al., 2007) allows load as long as the pain stays limited and is not worse the next morning; the resumption rule below is stricter (2/10 instead of 5/10).
