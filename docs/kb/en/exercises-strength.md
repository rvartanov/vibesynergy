# Exercise library: strength

## What this is
Every strength exercise a workout can name, explained once and well: how you do it, what to look out for, the mistakes that often happen, an easier and a harder variant and when to be careful. The library is in four articles: `exercises-strength` (strength), `exercises-core` (trunk and hip stability), `exercises-mobility` (mobility) and `exercises-activation` (activation and dynamic warm-up). The portal shows the explanation under the exercise in a workout; the AI coach reads it with `vibesynergy_exercises`.

The explanation follows the usual teaching material of strength and conditioning. Why and how much is not here but in the methods: strength in `season-method` and `evidence-concurrent-strength` (STR-1 to STR-4), mobility in `mobility-method` and `evidence-mobility`. "Careful" is a signal for the coach and the athlete, not a ban: with a complaint the coach adjusts the exercise per `injury-method`.

## Shape
One table per exercise, with a fixed id as its name (lower case letters, digits and `_`). Every field has a Dutch (`nl`) and an English (`en`) text:

- `category`: `strength`, `core`, `mobility` or `activation`;
- `name`: the name; `aliases`: other names in both languages (a workout may use them);
- `garmin`: the Garmin exercise codes (`CATEGORY/NAME`) that are this exercise; a code belongs to one exercise;
- `garmin_near` (optional): the closest Garmin exercise, when Garmin does not have the exercise itself; the watch then shows that name instead of "Go";
- `area`: muscles or area; `equipment`: equipment;
- `summary`: one line on what the exercise is for;
- `steps`: how you do it, 3 to 5 short steps;
- `cue`: the main thing to focus on;
- `mistakes`: 1 to 3 common mistakes;
- `lighter` and `harder`: an easier and a harder variant;
- `careful`: when to be careful, as a signal;
- `kb` (optional): articles or rules that support a claim;
- `loaded` (optional): `true` if the exercise is done with an external weight; a workout line then gets `weight=` and `src=` (`strength-load-method`);
- `reference` and `factor` (optional, together): a related exercise whose weight, times the factor, gives an estimate for this exercise (step 3 of `strength-load-method`). An estimate from practice, deliberately on the low side;

Every exercise that a template in `workout-method` names is here; a test guards that. Images are not in these articles: they come from an image set that ships with the app and find an exercise by its id.
